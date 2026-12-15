"""Import measured completion counts for approved exports only."""

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import AudienceResult, Clip, Project
from app.taste import FeedbackSignal

router = APIRouter(prefix="/api/audience")


def approved():
    return (select(Clip, Project, AudienceResult)
            .join(Project, Clip.project_id == Project.id)
            .outerjoin(AudienceResult, (Clip.id == AudienceResult.clip_id)
                       & (Clip.edit_revision == AudienceResult.revision))
            .where(Clip.status == "approved", Project.deleted.is_(False)))


@router.get("/template")
async def template(session: AsyncSession = Depends(get_session)):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["clip_id", "revision", "platform", "title", "views", "completions"])
    for clip, project, result in await session.execute(approved()):
        writer.writerow([clip.id, clip.edit_revision, project.platform, "Clip: " + clip.title,
                         result.views if result else "", result.completions if result else ""])
    return Response(output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=cutroom-results.csv"})


@router.post("/import")
async def upload_results(file: UploadFile, session: AsyncSession = Depends(get_session)):
    data = await file.read(2_000_001)
    if len(data) > 2_000_000:
        raise HTTPException(413, "Choose a CSV under 2 MB.")
    valid = {(c.id, c.edit_revision): p.platform for c, p, _ in await session.execute(approved())}
    rows = {}
    number = 1
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), strict=True)
        for number, row in enumerate(reader, 2):
            if row["views"] == row["completions"] == "":
                continue
            key = row["clip_id"], int(row["revision"])
            views, complete = int(row["views"]), int(row["completions"])
            if (key in rows or key not in valid or valid[key] != row["platform"]
                    or not 0 <= complete <= views <= 2_147_483_647):
                raise ValueError
            rows[key] = dict(clip_id=key[0], revision=key[1], views=views, completions=complete)
    except (KeyError, TypeError, ValueError, csv.Error):
        raise HTTPException(422, f"Check IDs, revisions and counts on row {number}.") from None
    if not rows or len(rows) > 1000:
        raise HTTPException(422, "Include counts for 1–1000 approved clips.")
    stmt = insert(AudienceResult).values(list(rows.values()))
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["clip_id", "revision"],
        set_={"views": stmt.excluded.views, "completions": stmt.excluded.completions},
    ))
    await session.commit()
    return {"updated": len(rows)}


async def measured_feedback(session, project):
    query = approved().where(Project.brand_folder_id == project.brand_folder_id,
                             Project.platform == project.platform, AudienceResult.views >= 100)
    records = (await session.execute(query.order_by(Project.created_at.desc()).limit(100))).all()
    if len(records) < 3:
        return []
    mean = sum(r.completions / r.views for _, _, r in records) / len(records)
    result = []
    for clip, _, row in records:
        difference = (row.completions / row.views - mean) * row.views / (row.views + 100)
        if abs(difference) >= 0.08:
            decision = "approved" if difference > 0 else "rejected"
            result.append(FeedbackSignal(decision, "relative completion", clip.title))
    return result


@router.get("")
async def results(session: AsyncSession = Depends(get_session)):
    return [{"title": clip.title, "platform": p.platform, "views": r.views,
             "completions": r.completions}
            for clip, p, r in await session.execute(approved()) if r]
