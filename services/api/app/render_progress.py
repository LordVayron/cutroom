"""Fenced render telemetry and cooperative, low-priority background work."""
import json
import shutil
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update

from app.config import settings
from app.db import SessionLocal
from app.models import Clip, Job, Project

render_owner: ContextVar[tuple[str, str, bool] | None] = ContextVar("render_owner", default=None)


class RenderYield(Exception):
    """A background render yielded to an explicit request (not a failure)."""


class RenderLeaseLost(Exception):
    pass


class RenderObsolete(Exception):
    """An edit/generation changed while speculative work was in flight."""


async def report(clip_id: str, stage: str, percent: float | None = None) -> None:
    owner = render_owner.get()
    if not owner:
        return
    job_id, token, background = owner
    async with SessionLocal() as session:
        job = await session.scalar(select(Job).where(
            Job.id == job_id, Job.lock_token == token, Job.status == "running",
            Job.lease_expires_at > datetime.now(UTC),
        ).with_for_update())
        if not job:
            raise RenderLeaseLost("Render lease no longer belongs to this worker")
        if background and job.priority < 0 and stage != "done":
            foreground = await session.scalar(select(Job.id).where(
                Job.status == "pending", Job.priority >= 0,
                Job.run_after <= datetime.now(UTC),
            ).limit(1))
            if foreground:
                raise RenderYield()
        clip = await session.get(Clip, clip_id)
        project = await session.get(Project, job.project_id) if background else None
        if background and (not project or project.archived or project.deleted):
            raise RenderObsolete()
        suffix = f"{clip.id}:v{_render_version()}:r{clip.edit_revision}" if clip else ""
        if job.kind == "render" and (
            not clip or not clip.is_current or not job.idempotency_key.endswith(suffix)
        ):
            raise RenderObsolete()
        old = json.loads(job.progress or "{}")
        started = old.get("started_at") if old.get("clip_id") == clip_id else None
        now = time.time()
        timings = dict(old.get("stage_seconds", {})) if started else {}
        if started and old.get("stage") != stage:
            timings[old["stage"]] = round(now - old.get("stage_started_at", now), 2)
        stage_started = old.get("stage_started_at", now) if old.get("stage") == stage else now
        job.progress = json.dumps({
            "clip_id": clip_id, "revision": clip.edit_revision if clip else 0,
            "stage": stage, "encoding_percent": percent, "background": background,
            "started_at": started or now, "updated_at": now,
            "stage_started_at": stage_started, "stage_seconds": timings,
        })
        await session.commit()


def _render_version():
    from app.media import CURRENT_RENDER_VERSION
    return CURRENT_RENDER_VERSION


async def enqueue_factory(session, project_id: str) -> None:
    """Commit revision-specific render jobs with successful intake."""
    from app.media import CURRENT_RENDER_VERSION
    from app.queue import create_job

    project = await session.get(Project, project_id)
    if not project or project.archived or project.deleted or project.status != "ready":
        return
    clips = await session.scalars(select(Clip).where(
        Clip.project_id == project_id, Clip.is_current.is_(True),
        Clip.status == "candidate",
    ).order_by(Clip.rank))
    # Give every episode one preview before filling the rest of the batch.
    for index, clip in enumerate(clips):
        await create_job(session, kind="render", project_id=project_id, clip_id=clip.id,
                         key_suffix=f"{clip.id}:v{CURRENT_RENDER_VERSION}:r{clip.edit_revision}",
                         priority=-5 if index == 0 else -6)


async def enqueue_neighbors(session, project_id: str, clip_id: str) -> None:
    """Only two speculative clips, one encoder, no provider calls, no low-disk work."""
    from app.media import CURRENT_RENDER_VERSION
    from app.queue import create_job

    if settings.background_render_count <= 0:
        return
    if shutil.disk_usage(settings.storage_path).free < settings.background_min_free_gb * 1024**3:
        return
    project = await session.get(Project, project_id)
    if not project or project.archived or project.deleted:
        return
    clips = list(await session.scalars(select(Clip).where(
        Clip.project_id == project_id, Clip.is_current.is_(True),
        Clip.status.in_(["candidate", "rendered"]), Clip.id != clip_id,
    ).order_by(Clip.rank)))
    count = 0
    for clip in clips:
        if (clip.render_path and clip.render_version >= CURRENT_RENDER_VERSION
                and Path(clip.render_path).exists()):
            continue
        await create_job(session, kind="render", project_id=project_id, clip_id=clip.id,
                         key_suffix=f"{clip.id}:v{CURRENT_RENDER_VERSION}:r{clip.edit_revision}",
                         priority=-10)
        count += 1
        if count >= min(2, settings.background_render_count):
            break
    await session.commit()


async def reset_yielded_clip(session, clip_id: str | None) -> None:
    if clip_id:
        await session.execute(update(Clip).where(
            Clip.id == clip_id, Clip.status == "rendering",
        ).values(status="candidate"))


async def publish_render(session, clip: Clip, output: Path, destination: Path,
                         was_approved: bool) -> None:
    """Only the current lease/revision may replace the visible MP4 and DB pointer."""
    await session.refresh(clip)
    owner = render_owner.get()
    if owner:
        job = await session.scalar(select(Job).where(
            Job.id == owner[0], Job.lock_token == owner[1], Job.status == "running",
            Job.lease_expires_at > datetime.now(UTC),
        ).with_for_update().execution_options(populate_existing=True))
        if not job:
            raise RenderLeaseLost()
        progress = json.loads(job.progress or "{}")
        if progress.get("revision") != clip.edit_revision or not clip.is_current:
            raise RenderObsolete()
    if output != destination:
        output.replace(destination)
        output.with_suffix(".captions.ass").replace(destination.with_suffix(".captions.ass"))
    if owner and owner[2]:
        # The first successful automatic render unlocks review without
        # overwriting an approval made while another clip was encoding.
        await session.execute(update(Project).where(
            Project.id == clip.project_id, Project.status == "ready",
        ).values(status="review"))
    clip.render_path = str(destination)
    clip.render_version = _render_version()
    clip.status = "approved" if was_approved and clip.quality_status != "failed" else "rendered"
    await session.commit()
