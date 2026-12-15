"""Read-only performance sync for explicitly linked approved revisions."""

import asyncio
import json
import logging
import math
import os
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, get_session
from app.models import Clip, Project, SocialPost
from app.taste import FeedbackSignal

router = APIRouter(prefix="/api/audience/social")
logger = logging.getLogger(__name__)
SERVICES = {"reels": "instagram", "shorts": "youtube", "linkedin": "linkedin", "tiktok": "tiktok"}
COUNTS = {"views", "impressions", "reach", "comments", "reactions", "shares", "saves"}
QUERY = """query Performance {
  post(input: {id: $id}) {
    id status channelService metricsUpdatedAt metrics { type value unit }
  }
}"""


class Link(BaseModel):
    clip_id: str = Field(max_length=36)
    revision: int = Field(ge=0)
    refresh_only: bool = False
    post_id: str = Field(pattern=r"^[A-Fa-f0-9]{24}$")


def configured():
    return bool(os.getenv("BUFFER_API_KEY", "").strip())


def parse_post(post, key, platform):
    if not post or post.get("id") != key or post.get("status") != "sent":
        raise HTTPException(422, "Choose a published Buffer post.")
    if platform not in SERVICES or post.get("channelService") != SERVICES[platform]:
        raise HTTPException(422, "The published channel must match the clip platform.")
    metrics = {}
    for metric in post.get("metrics") or []:
        name, value = metric.get("type"), metric.get("value")
        if (name in COUNTS and metric.get("unit") == "count"
                and type(value) in {int, float} and math.isfinite(value) and value >= 0
                and value == int(value)):
            metrics[name] = int(value)
    if not metrics:
        raise HTTPException(422, "No metrics available yet. Check Buffer insights access.")
    stamp = post.get("metricsUpdatedAt")
    return metrics, datetime.fromisoformat(stamp).astimezone(UTC) if stamp else None


async def fetch_metrics(post_id, platform):
    token = os.getenv("BUFFER_API_KEY", "").strip()
    if not token:
        raise HTTPException(503, "Configure Buffer locally to start syncing.")
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            response = await client.post(
                "https://api.buffer.com",
                headers={"Authorization": "Bearer " + token},
                json={"query": QUERY.replace("$id", json.dumps(post_id))},
            )
            if response.status_code == 429:
                raise HTTPException(429, "Buffer rate limit reached. Try again later.")
            response.raise_for_status()
            payload = response.json()
            if payload.get("errors"):
                raise HTTPException(502, "Check Buffer post ID and insights access.")
            return parse_post(payload["data"]["post"], post_id, platform)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(502, "Could not read Buffer metrics. Check local access.") from None


def approved_posts():
    return (select(SocialPost, Clip, Project)
            .join(Clip, (SocialPost.clip_id == Clip.id)
                  & (SocialPost.revision == Clip.edit_revision))
            .join(Project, Clip.project_id == Project.id)
            .where(Clip.status == "approved", Project.deleted.is_(False)))


def snapshot(row):
    return dict(clip_id=row.clip_id, revision=row.revision, post_id=row.post_id,
                metrics=json.loads(row.metrics), updated_at=row.updated_at,
                checked_at=row.checked_at, error=row.error)


@router.get("")
async def reports(session: AsyncSession = Depends(get_session)):
    rows = await session.execute(
        select(SocialPost, Clip, Project).join(Clip, SocialPost.clip_id == Clip.id)
        .join(Project, Clip.project_id == Project.id).where(Project.deleted.is_(False))
        .order_by(SocialPost.checked_at.desc())
    )
    posts = [
        dict(**snapshot(row), title=c.title, platform=p.platform,
             active=c.status == "approved" and c.edit_revision == row.revision and not p.archived)
        for row, c, p in rows
    ]
    choices = []
    if configured():
        approved = await session.execute(
            select(Clip, Project).join(Project, Clip.project_id == Project.id)
            .where(Clip.status == "approved", Project.deleted.is_(False),
                   Project.archived.is_(False)).order_by(Project.created_at.desc(), Clip.rank)
        )
        taken = {(p["clip_id"], p["revision"]) for p in posts}
        choices = [dict(clip_id=c.id, revision=c.edit_revision, title=c.title,
                        project=p.title, platform=p.platform)
                   for c, p in approved if (c.id, c.edit_revision) not in taken]
    return dict(configured=configured(), posts=posts, choices=choices)


@router.post("")
async def link(item: Link, session: AsyncSession = Depends(get_session)):
    statement = (select(Clip, Project).join(Project, Clip.project_id == Project.id)
                 .where(Clip.id == item.clip_id, Clip.status == "approved",
                        Clip.edit_revision == item.revision, Project.deleted.is_(False),
                        Project.archived.is_(False)))
    result = (await session.execute(statement)).first()
    if not result:
        raise HTTPException(409, "Reopen the approved revision before linking.")
    platform = result[1].platform
    identity = (item.clip_id, item.revision)
    previous = await session.get(SocialPost, identity)
    if item.refresh_only and (not previous or previous.post_id != item.post_id):
        raise HTTPException(409, "Post disconnected. Reopen Buffer performance.")
    if previous and previous.post_id != item.post_id:
        raise HTTPException(409, "Disconnect the previous post before linking another.")
    await session.commit()
    metrics, stamp = await fetch_metrics(item.post_id, platform)
    if not (await session.execute(statement.with_for_update())).first():
        raise HTTPException(409, "The clip changed during sync.")
    row = await session.get(SocialPost, identity, with_for_update=True, populate_existing=True)
    if previous and not row:
        raise HTTPException(409, "Post disconnected during sync.")
    if row and row.post_id != item.post_id:
        raise HTTPException(409, "Disconnect the previous post before linking another.")
    if not row:
        row = SocialPost(**item.model_dump(exclude={"refresh_only"}))
        session.add(row)
    if not row.updated_at or (stamp and stamp >= row.updated_at):
        row.metrics, row.updated_at = json.dumps(metrics), stamp
    row.checked_at, row.error = datetime.now(UTC), None
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "This post is already linked to another revision.") from None
    return snapshot(row)


@router.delete("")
async def disconnect(item: Link, session: AsyncSession = Depends(get_session)):
    row = await session.get(SocialPost, (item.clip_id, item.revision), with_for_update=True)
    if row and row.post_id == item.post_id:
        await session.delete(row)
        await session.commit()
    return {"disconnected": True}


async def sync_due(session):
    now = datetime.now(UTC)
    statement = (approved_posts().where(
        Project.archived.is_(False), SocialPost.checked_at < now - timedelta(days=1)
    ).order_by(SocialPost.checked_at).limit(5))
    pending = [(row.clip_id, row.revision, row.post_id, project.platform)
               for row, _, project in await session.execute(statement)]
    await session.commit()
    for clip_id, revision, post_id, platform in pending:
        error = None
        try:
            metrics, stamp = await fetch_metrics(post_id, platform)
        except HTTPException as exc:
            error = exc.detail
        current = approved_posts().where(
            Project.archived.is_(False), SocialPost.clip_id == clip_id,
            SocialPost.revision == revision, SocialPost.post_id == post_id,
            SocialPost.checked_at < now - timedelta(days=1),
        ).with_for_update().execution_options(populate_existing=True)
        row = (await session.execute(current)).scalar_one_or_none()
        if not row:
            await session.commit()
            continue
        if not error and (not row.updated_at or (stamp and stamp >= row.updated_at)):
            row.metrics, row.updated_at = json.dumps(metrics), stamp
        row.error = error
        row.checked_at = now
        await session.commit()
        if row.error:
            break


async def schedule():
    while True:
        if configured():
            try:
                async with SessionLocal() as session:
                    await sync_due(session)
            except Exception:
                logger.warning("Audience sync deferred until the next check")
        await asyncio.sleep(600)


async def social_feedback(session, project):
    statement = approved_posts().where(
        Project.brand_folder_id == project.brand_folder_id,
        Project.platform == project.platform,
        SocialPost.error.is_(None),
    ).order_by(Project.created_at.desc()).limit(100)
    cohorts = {"views": [], "impressions": []}
    for row, clip, _ in await session.execute(statement):
        counts = json.loads(row.metrics)
        base = "views" if "views" in counts else "impressions"
        exposure = counts.get(base, 0)
        if exposure >= 100 and "reactions" in counts and "comments" in counts:
            rate = (counts["reactions"] + counts["comments"]) / exposure
            cohorts[base].append((clip.title, rate, exposure))
    signals = []
    for cohort in cohorts.values():
        if len(cohort) < 3:
            continue
        average = sum(rate for _, rate, _ in cohort) / len(cohort)
        for title, rate, size in cohort:
            deviation = (rate-average) * size / (size+200)
            if abs(deviation) >= max(0.005, average*0.20):
                decision = "approved" if deviation > 0 else "rejected"
                signals.append(FeedbackSignal(decision, "relative engagement", title))
    return signals
