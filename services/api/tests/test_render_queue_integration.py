"""Opt-in real PostgreSQL checks in a new disposable, isolated schema."""
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main, render_progress, worker
from app.db import Base
from app.media import CURRENT_RENDER_VERSION
from app.models import Clip, Job, Project
from app.queue import create_job

pytestmark = pytest.mark.skipif(not os.getenv("CUTROOM_TEST_DATABASE_URL"),
                                reason="Requires explicit isolated PostgreSQL test opt-in")


@pytest_asyncio.fixture
async def sessions(monkeypatch):
    schema = "render_test_" + uuid4().hex
    engine = create_async_engine(os.environ["CUTROOM_TEST_DATABASE_URL"],
                                 execution_options={"schema_translate_map": {None: schema}})
    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(render_progress, "SessionLocal", factory)
    try:
        yield factory
    finally:
        async with engine.begin() as connection:
            # Only this fixture's unique schema, never the user's app schema.
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


async def seed(factory):
    async with factory() as session:
        project = Project(title="Synthetic queue regression", status="ready")
        session.add(project)
        await session.flush()
        clip = Clip(project_id=project.id, rank=1, title="Synthetic clip", start_seconds=0,
                    end_seconds=4, original_start_seconds=0, original_end_seconds=4,
                    score=.9, rationale="Test", generation=1)
        session.add(clip)
        await session.flush()
        job = await create_job(session, kind="render", project_id=project.id, clip_id=clip.id,
                               key_suffix=f"{clip.id}:v{CURRENT_RENDER_VERSION}:r0", priority=-10)
        await session.commit()
        return project.id, clip.id, job.id


@pytest.mark.asyncio
async def test_foreground_priority_and_global_worker_bound(sessions):
    project_id, _, background_id = await seed(sessions)
    async with sessions() as session:
        foreground = await create_job(session, kind="score", project_id=project_id, priority=10)
        await session.commit()
    claimed = await worker.claim_job()
    assert claimed[0] == foreground.id
    assert claimed[0] != background_id
    assert await worker.claim_job() is None


@pytest.mark.asyncio
async def test_fenced_progress_and_preemption(sessions):
    project_id, clip_id, job_id = await seed(sessions)
    claimed_id, token = await worker.claim_job()
    context = render_progress.render_owner.set((claimed_id, token, True))
    try:
        await render_progress.report(clip_id, "encoding", 32)
        async with sessions() as session:
            progress = json.loads((await session.get(Job, job_id)).progress)
            assert progress["encoding_percent"] == 32
            await create_job(session, kind="score", project_id=project_id, priority=10)
            await session.commit()
        with pytest.raises(render_progress.RenderYield):
            await render_progress.report(clip_id, "encoding", 35)
    finally:
        render_progress.render_owner.reset(context)
    context = render_progress.render_owner.set((claimed_id, "wrong-token", False))
    try:
        with pytest.raises(render_progress.RenderLeaseLost):
            await render_progress.report(clip_id, "checking")
    finally:
        render_progress.render_owner.reset(context)


@pytest.mark.asyncio
async def test_revision_changes_invalidate_speculative_work(sessions):
    _, clip_id, _ = await seed(sessions)
    job_id, token = await worker.claim_job()
    async with sessions() as session:
        (await session.get(Clip, clip_id)).edit_revision = 1
        await session.commit()
    context = render_progress.render_owner.set((job_id, token, True))
    try:
        with pytest.raises(render_progress.RenderObsolete):
            await render_progress.report(clip_id, "checking")
    finally:
        render_progress.render_owner.reset(context)


@pytest.mark.asyncio
async def test_manual_request_promotes_existing_background_job(sessions):
    project_id, clip_id, job_id = await seed(sessions)
    async with sessions() as session:
        accepted = await main.render_clip(project_id, clip_id, session)
        assert accepted.job_id == job_id
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job.priority == 10
        assert len(list(await session.scalars(select(Job)))) == 1


@pytest.mark.asyncio
async def test_expired_lease_is_reclaimed(sessions):
    _, _, job_id = await seed(sessions)
    _, old_token = await worker.claim_job()
    async with sessions() as session:
        (await session.get(Job, job_id)).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    _, new_token = await worker.claim_job()
    assert old_token != new_token


@pytest.mark.asyncio
async def test_background_yield_does_not_consume_retries(sessions, monkeypatch):
    from unittest.mock import AsyncMock
    project_id, clip_id, job_id = await seed(sessions)
    async with sessions() as session:
        (await session.get(Clip, clip_id)).status = "rendering"
        await session.commit()
    monkeypatch.setattr(worker, "process_render", AsyncMock(
        side_effect=render_progress.RenderYield()
    ))
    await worker.run_job(*(await worker.claim_job()))
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job.status == "pending" and job.attempt == 0
        assert job.lock_token is None and job.last_error is None
        assert (await session.get(Clip, clip_id)).status == "candidate"
        assert (await session.get(Project, project_id)).status == "ready"


@pytest.mark.asyncio
async def test_background_failure_preserves_project_approval(sessions, monkeypatch):
    from unittest.mock import AsyncMock
    project_id, clip_id, _ = await seed(sessions)
    async with sessions() as session:
        (await session.get(Project, project_id)).status = "approved"
        (await session.get(Clip, clip_id)).status = "rendering"
        await session.commit()
    monkeypatch.setattr(worker, "process_render", AsyncMock(
        side_effect=RuntimeError("test failure")
    ))
    await worker.run_job(*(await worker.claim_job()))
    async with sessions() as session:
        assert (await session.get(Project, project_id)).status == "approved"
        assert (await session.get(Clip, clip_id)).status == "candidate"


@pytest.mark.asyncio
async def test_low_disk_does_not_queue_speculative_work(sessions, monkeypatch):
    from types import SimpleNamespace
    project_id, clip_id, _ = await seed(sessions)
    monkeypatch.setattr(render_progress.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    async with sessions() as session:
        await render_progress.enqueue_neighbors(session, project_id, clip_id)
        assert len(list(await session.scalars(select(Job)))) == 1


@pytest.mark.asyncio
async def test_worker_renders_then_prepares_neighbors(sessions, tmp_path, monkeypatch):
    import subprocess

    from app.config import settings

    source = tmp_path / "synthetic.mp4"
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
        "color=c=green:size=320x180:rate=24:duration=2", "-f", "lavfi", "-i",
        "sine=frequency=440:duration=2", "-shortest", "-c:v", "libx264",
        "-c:a", "aac", str(source),
    ], check=True)
    monkeypatch.setattr(settings, "storage_path", tmp_path)
    monkeypatch.setattr(settings, "background_min_free_gb", 0)
    project_id, clip_id, job_id = await seed(sessions)
    async with sessions() as session:
        project = await session.get(Project, project_id)
        project.source_path = str(source)
        project.duration_seconds = 2
        clip = await session.get(Clip, clip_id)
        clip.end_seconds = clip.original_end_seconds = 2
        clip.speaker_focus = "center"
        (await session.get(Job, job_id)).priority = 10
        for rank in (2, 3):
            session.add(Clip(project_id=project_id, rank=rank, title="Synthetic neighbor",
                             start_seconds=0, end_seconds=2, original_start_seconds=0,
                             original_end_seconds=2, score=.8, rationale="Test", generation=1,
                             speaker_focus="center"))
        await session.commit()
    await worker.run_job(*(await worker.claim_job()))
    async with sessions() as session:
        clip = await session.get(Clip, clip_id)
        assert clip.status == "rendered"
        assert clip.render_version == CURRENT_RENDER_VERSION
        assert json.loads((await session.get(Job, job_id)).progress)["stage"] == "done"
        background = list(await session.scalars(select(Job).where(Job.priority < 0)))
        assert len(background) == 2
        assert (await session.get(Project, project_id)).status == "review"
    background_id, token = await worker.claim_job()
    await worker.run_job(background_id, token)
    async with sessions() as session:
        job = await session.get(Job, background_id)
        assert job.status == "done"
        assert (await session.get(Clip, job.clip_id)).status == "rendered"
        assert (await session.get(Project, project_id)).status == "review"


@pytest.mark.asyncio
@pytest.mark.parametrize("interruption", ["lease", "edit"])
async def test_stale_worker_cannot_publish_media(sessions, tmp_path, interruption):
    _, clip_id, job_id = await seed(sessions)
    _, token = await worker.claim_job()
    context = render_progress.render_owner.set((job_id, token, True))
    try:
        await render_progress.report(clip_id, "checking")
        async with sessions() as session:
            if interruption == "lease":
                (await session.get(Job, job_id)).lock_token = "new-owner"
            else:
                (await session.get(Clip, clip_id)).edit_revision = 1
            await session.commit()
        partial = tmp_path / "unpublished.mp4"
        partial.write_bytes(b"synthetic incomplete file")
        destination = tmp_path / "visible.mp4"
        destination.write_bytes(b"previous reviewed file")
        expected = (render_progress.RenderLeaseLost if interruption == "lease"
                    else render_progress.RenderObsolete)
        async with sessions() as session:
            clip = await session.get(Clip, clip_id)
            with pytest.raises(expected):
                await render_progress.publish_render(session, clip, partial, destination, False)
        assert destination.read_bytes() == b"previous reviewed file"
        assert partial.exists()
    finally:
        render_progress.render_owner.reset(context)


@pytest.mark.asyncio
async def test_existing_v19_render_remains_playable_and_approvable(sessions, tmp_path):
    project_id, clip_id, _ = await seed(sessions)
    media_file = tmp_path / "existing.mp4"
    media_file.write_bytes(b"existing reviewed media")
    async with sessions() as session:
        clip = await session.get(Clip, clip_id)
        clip.status = "rendered"
        clip.render_version = 19
        clip.render_path = str(media_file)
        clip.quality_status = "passed"
        (await session.get(Project, project_id)).status = "review"
        await session.commit()
    async with sessions() as session:
        project = await main.load_project(session, project_id)
        assert main.clip_out(project.clips[0], project).render_url
        approved = await main.approve_clip(project_id, clip_id, None, session)
        assert approved.clips[0].status == "approved"


@pytest.mark.asyncio
async def test_link_to_highlights_without_title_or_watermark(sessions, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from httpx import ASGITransport, AsyncClient

    from app import pipeline

    async def database():
        async with sessions() as session:
            yield session

    async def download(url, destination, max_height):
        source = destination / "source.mp4"
        import subprocess

        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "color=c=green:size=320x180:rate=3:duration=60", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=60", "-shortest", "-c:v", "libx264",
            "-c:a", "aac", str(source),
        ], check=True)
        cues = [
            {"tStartMs": i * 5000, "dDurationMs": 4900,
             "segs": [{"utf8": f"Why did lesson {i} change our approach to growing basil?"}]}
            for i in range(12)
        ]
        (destination / "source.en.json3").write_text(json.dumps({"events": cues}))
        return source, "Kitchen gardens"

    monkeypatch.setitem(main.app.dependency_overrides, main.get_session, database)
    monkeypatch.setattr(main, "notify_worker", AsyncMock())
    monkeypatch.setattr(pipeline.settings, "storage_path", tmp_path)
    monkeypatch.setattr(pipeline, "download_source", download)
    monkeypatch.setattr(pipeline.settings, "background_min_free_gb", 0)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as api:
        folder = await api.post("/api/brand-folders", data={"name": "Garden"},
                                files={"watermark": ("", b"", "application/octet-stream")})
        assert folder.status_code == 201
        assert folder.json()["watermark_url"] is None
        created = await api.post("/api/projects", data={
            "auto_render": "true",
            "source_url": "https://example.com/garden", "brand_folder_id": folder.json()["id"],
        })
        assert created.status_code == 202
        project_id = created.json()["id"]
        await worker.run_job(*await worker.claim_job())
        async with sessions() as session:
            await render_progress.enqueue_factory(session, project_id)
            await session.commit()
            renders = list(await session.scalars(select(Job).where(Job.kind == "render")))
        detail = (await api.get(f"/api/projects/{project_id}")).json()
        response = await api.get(f"/api/projects/{project_id}/source",
                                 headers={"Range": "bytes=0-19"})
        assert response.status_code == 206 and len(response.content) == 20
        assert detail["title"] == "Kitchen gardens"
        assert detail["status"] == "ready"
        assert detail["clips"]
        assert len(renders) == len(detail["clips"])
        assert all(j.priority in {-5, -6} and j.status == "pending" for j in renders)
        assert [j.clip_id for j in renders if j.priority == -5] == [detail["clips"][0]["id"]]
        assert {j.clip_id for j in renders} == {c["id"] for c in detail["clips"]}
        assert all(c["render_progress"] for c in detail["clips"])

        from pathlib import Path

        job_id, token = await worker.claim_job()
        await worker.run_job(job_id, token)
        async with sessions() as session:
            job = await session.get(Job, job_id)
            clip = await session.get(Clip, job.clip_id)
            assert job.status == "done", job.last_error
            assert clip.status == "rendered" and clip.quality_report
            assert Path(clip.render_path).stat().st_size > 0


@pytest.mark.asyncio
async def test_batch_edition_and_audience_import(sessions, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from httpx import ASGITransport, AsyncClient

    from app import broll
    from app.models import TranscriptSegment
    from app.performance import measured_feedback

    monkeypatch.setattr(broll.settings, "storage_path", tmp_path)
    key = "c" * 64
    broll.library().mkdir()
    asset = broll.asset_path(key)
    asset.touch()
    asset.with_suffix(".json").write_text(json.dumps({
        "tags": "Correction", "duration": 4, "id": key, "license_note": "Original",
    }))

    async def database():
        async with sessions() as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, main.get_session, database)
    monkeypatch.setattr(main, "notify_worker", AsyncMock())
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as api:
        url = "https://example.com/a"
        bad = await api.post("/api/projects", data={"source_url": url + "\ninvalid"})
        assert bad.status_code == 422
        assert (await api.get("/api/projects")).json() == []
        good = await api.post("/api/projects", data={"source_url": f"{url}\n{url}\n{url}2"})
        assert good.status_code == 202
        assert len((await api.get("/api/projects")).json()) == 2
        async with sessions() as session:
            assert len((await session.scalars(select(Job))).all()) == 2
            source = tmp_path / "video.mp4"
            source.touch()
            project = await session.get(Project, good.json()["id"])
            project.source_path = str(source)
            project.duration_seconds = 100
            project.status = "approved"
            line = TranscriptSegment(project_id=project.id, start_seconds=1, end_seconds=10,
                                     text="Original text")
            session.add(line)
            await session.flush()
            clips = [Clip(project_id=project.id, rank=i, title=f"Title {i}",
                          start_seconds=1, end_seconds=10, status="approved", score=0.8,
                          generation=1, rationale="Test", original_start_seconds=1,
                          original_end_seconds=10,
                          caption_overrides=json.dumps({line.id: "Correction"}))
                     for i in range(1, 4)]
            session.add_all(clips)
            await session.commit()
        path = f"/api/projects/{project.id}/clips/{clips[0].id}/editions/linkedin"
        from app import stock
        assert not stock.enabled(project.id)
        automatic = await api.post(path.replace("linkedin", "tiktok") + "?style=stock")
        assert automatic.status_code == 200
        assert stock.enabled(automatic.json()["id"])
        assert not stock.enabled(project.id)
        cutaway_path = path.replace("linkedin", "tiktok") + "?style=cutaways"
        assert (await api.post(cutaway_path)).status_code == 422
        variant = await api.post(cutaway_path, data={"cutaway_ids": key})
        assert variant.status_code == 200, variant.text
        assert broll.selection(variant.json()["id"])[0]["id"] == key
        assert broll.selection(project.id) == []
        assert variant.json()["clips"][0]["render_progress"]["stage"] == "queued"
        style_path = path.replace("linkedin", "tiktok") + "?style=punchy"
        version = (await api.post(style_path)).json()
        assert version["clips"][0]["caption_motion"] == "kinetic"
        assert version["clips"][0]["caption_words_per_phrase"] == 2
        assert version["clips"][0]["render_progress"]["stage"] == "queued"
        assert (await api.post(style_path)).json()["id"] == version["id"]
        edition = (await api.post(path)).json()
        assert edition["id"] == (await api.post(path)).json()["id"]
        assert edition["platform"] == "linkedin"
        assert edition["clips"][0]["status"] == "candidate"
        new_id = edition["transcript"][0]["id"]
        assert new_id != line.id
        assert edition["clips"][0]["caption_overrides"] == {new_id: "Correction"}
        assert len((await api.get("/api/audience/template")).text.splitlines()) == 4

        async def upload(count):
            csv = "clip_id,revision,platform,views,completions\n" + "".join(
                f"{c.id},0,tiktok,1000,{n}\n"
                for c, n in zip(clips, (100, 500, count), strict=True)
            )
            return await api.post("/api/audience/import", files={"file": ("test.csv", csv)})

        assert (await upload(1001)).status_code == 422
        assert (await api.get("/api/audience")).json() == []
        assert (await upload(850)).json()["updated"] == 3
        assert (await upload(900)).json()["updated"] == 3
        assert len((await api.get("/api/audience")).json()) == 3
        async with sessions() as session:
            signals = await measured_feedback(session, project)
            assert {item.title: item.decision for item in signals} == {
                "Title 1": "rejected", "Title 3": "approved",
            }


@pytest.mark.asyncio
async def test_first_factory_render_can_be_approved(sessions, tmp_path):
    project_id, clip_id, job_id = await seed(sessions)
    _, token = await worker.claim_job()
    context = render_progress.render_owner.set((job_id, token, True))
    try:
        await render_progress.report(clip_id, "checking")
        path = tmp_path / "ready.mp4"
        path.touch()
        async with sessions() as session:
            clip = await session.get(Clip, clip_id)
            clip.quality_status = "passed"
            await session.commit()
            await render_progress.publish_render(session, clip, path, path, False)
        async with sessions() as session:
            result = await main.approve_clip(project_id, clip_id, None, session)
            assert result.status == "approved"
    finally:
        render_progress.render_owner.reset(context)


@pytest.mark.asyncio
async def test_director_timeline_round_trip_and_revision_fence(sessions):
    from fastapi import HTTPException

    from app.schemas import DirectorEditRequest, TimelineSpan

    project_id, clip_id, _ = await seed(sessions)
    async with sessions() as session:
        (await session.get(Project, project_id)).duration_seconds = 30
        await session.commit()
    edit = DirectorEditRequest(
        start_seconds=0, end_seconds=4, caption_accent="#ABCDEF", caption_words_per_phrase=3,
        expected_revision=0, timeline=[
            TimelineSpan(start=0, end=2, frame="left", offset_ms=120),
            TimelineSpan(start=2, end=2.5, skip=True),
            TimelineSpan(start=2.5, end=4, frame="right", gain=-8),
        ])
    async with sessions() as session:
        result = await main.update_director_cut(project_id, clip_id, edit, session)
        assert result.clips[0].timeline == edit.timeline
        assert result.clips[0].edit_revision == 1
    async with sessions() as session:
        loaded = await main.get_project(project_id, session)
        assert loaded.clips[0].timeline == edit.timeline
        with pytest.raises(HTTPException) as error:
            await main.update_director_cut(project_id, clip_id, edit, session)
        assert error.value.status_code == 409
        restored = await main.reset_director_cut(project_id, clip_id, session)
        assert restored.clips[0].timeline == []


@pytest.mark.asyncio
async def test_social_approved_revisions_and_learning(sessions, monkeypatch):
    from fastapi import HTTPException

    from app import social

    calls = []

    async def read(key, platform):
        calls.append(key)
        assert platform == "tiktok"
        if len(calls) > 3:
            raise HTTPException(429, "Rate limited")
        return {"views": 1000, "reactions": int(key[-1]) * 60, "comments": 0}, datetime.now(UTC)

    monkeypatch.setattr(social, "fetch_metrics", read)
    monkeypatch.setattr(social, "configured", lambda: True)
    async with sessions() as session:
        for n in range(3):
            pid, cid, _ = await seed(sessions)
            clip = await session.get(Clip, cid)
            item = social.Link(clip_id=cid, revision=0, post_id=str(n)*24)
            with pytest.raises(HTTPException, match="409"):
                await social.link(item, session)
            clip.title, clip.status = str(n), "approved"
            await session.commit()
            assert len((await social.reports(session))["choices"]) == 1
            await social.link(item, session)
            project = await session.get(Project, pid)
            signals = await social.social_feedback(session, project)
            if n < 2:
                assert not signals
        assert {(s.title, s.decision) for s in signals} == {("2", "approved"), ("0", "rejected")}
        row = await session.get(social.SocialPost, (cid, 0))
        row.checked_at -= timedelta(days=2)
        project.archived = True
        await session.commit()
        await social.sync_due(session)
        assert len(calls) == 3
        project.archived = False
        await session.commit()
        await social.sync_due(session)
        assert row.error and json.loads(row.metrics)["reactions"] == 120
        assert not await social.social_feedback(session, project)
        await social.sync_due(session)
        assert len(calls) == 4
        clip.edit_revision += 1
        await session.commit()
        report = await social.reports(session)
        assert not next(p for p in report["posts"] if p["clip_id"] == cid)["active"]
        await social.disconnect(item, session)
        assert len((await social.reports(session))["posts"]) == 2
        clip.edit_revision = 0
        await session.commit()
        with pytest.raises(HTTPException, match="409"):
            await social.link(item.model_copy(update={"refresh_only": True}), session)


@pytest.mark.asyncio
async def test_social_transport(monkeypatch):
    import httpx
    from fastapi import HTTPException

    from app import social

    key = "a"*24
    post = dict(id=key, status="sent", channelService="youtube", metrics=[
        dict(type="views", value=100, unit="count"),
        dict(type="comments", value=-1, unit="count"),
        dict(type="reactions", value=50, unit="percent"),
    ])

    async def read(self, url, headers, json):
        assert url == "https://api.buffer.com" and not self.follow_redirects
        assert key in json["query"] and "mutation" not in json["query"]
        assert headers["Authorization"].startswith("Bearer ")
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"data": {"post": post}})

    monkeypatch.setattr(httpx.AsyncClient, "post", read)
    monkeypatch.delenv("BUFFER_API_KEY", raising=False)
    with pytest.raises(HTTPException, match="503"):
        await social.fetch_metrics(key, "shorts")
    monkeypatch.setenv("BUFFER_API_KEY", "synthetic")
    assert await social.fetch_metrics(key, "shorts") == ({"views": 100}, None)
    with pytest.raises(HTTPException, match="422"):
        await social.fetch_metrics(key, "reels")
    post["status"] = "draft"
    with pytest.raises(HTTPException, match="422"):
        await social.fetch_metrics(key, "shorts")
