import json
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.db import Base

pytestmark = pytest.mark.skipif(not os.getenv("CUTROOM_TEST_DATABASE_URL"),
                                reason="Requires explicit isolated PostgreSQL test opt-in")


@pytest_asyncio.fixture
async def sessions():
    schema = "render_test_" + uuid4().hex
    engine = create_async_engine(os.environ["CUTROOM_TEST_DATABASE_URL"],
                                 execution_options={"schema_translate_map": {None: schema}})
    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        async with engine.begin() as connection:
            # Only this fixture's unique schema, never the user's app schema.
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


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
        source.touch()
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
    monkeypatch.setattr(pipeline, "probe_duration", AsyncMock(return_value=60))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as api:
        folder = await api.post("/api/brand-folders", data={"name": "Garden"},
                                files={"watermark": ("", b"", "application/octet-stream")})
        assert folder.status_code == 201
        assert folder.json()["watermark_url"] is None
        created = await api.post("/api/projects", data={
            "source_url": "https://example.com/garden", "brand_folder_id": folder.json()["id"],
        })
        assert created.status_code == 202
        project_id = created.json()["id"]
        async with sessions() as session:
            await pipeline.process_ingest(session, project_id)
        detail = (await api.get(f"/api/projects/{project_id}")).json()
        assert detail["title"] == "Kitchen gardens"
        assert detail["status"] == "ready"
        assert detail["clips"]
