import asyncio
import json
import os
import time
import uuid
import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import defer
from api.db import get_db, AsyncSessionLocal
from api.models import Job, JOBS_CHANNEL
from api.auth import require_auth
from api.pg_dsn import plain_dsn
from api.log_stream import channel_for, count_completed_lines
from api.sites import resolve_site, site_summary

router = APIRouter(prefix="/jobs", tags=["jobs"])

_TERMINAL_STATUSES = ("completed", "failed", "published")
_ACTIVE_STATUSES = ("pending", "running")
_KEEPALIVE_SECONDS = 15
_POLL_SECONDS = 2


class JobCreate(BaseModel):
    topic: str
    tone: str | None = None
    word_count: int | None = None
    instructions: str | None = None
    session_notes: str | None = None
    site: str | None = None  # site slug; None = the default site


def _serialize(job: Job, include_result: bool = False) -> dict:
    d = {
        "id": str(job.id),
        "topic": job.topic,
        "tone": job.tone,
        "word_count": job.word_count,
        "instructions": job.instructions,
        "session_notes": job.session_notes,
        "status": job.status,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "current_node": job.current_node,
        "error": job.error,
        "site": site_summary(job.site),
    }
    if include_result:
        d["result"] = job.result
    return d


@router.get("")
async def list_jobs(db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """List all jobs ordered newest first."""
    result = await db.execute(select(Job).order_by(desc(Job.created_at)))
    return [_serialize(j) for j in result.scalars().all()]


@router.post("", status_code=201)
async def create_job(body: JobCreate, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Add a new job to the queue as pending."""
    from agentic.config import Config
    try:
        site = await resolve_site(db, body.site)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    job = Job(
        site=site,
        topic=body.topic,
        tone=body.tone or Config.BLOG_TONE,
        word_count=body.word_count or Config.WORD_COUNT_TARGET,
        instructions=body.instructions,
        session_notes=body.session_notes,
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return _serialize(job)


async def _active_jobs_payload() -> str:
    """Serialize the pending/running jobs (newest first) as a JSON array.

    Uses a short-lived session per snapshot, and skips loading the large
    `logs`/`result` columns, which _serialize doesn't emit for list views.
    """
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Job)
            .where(Job.status.in_(_ACTIVE_STATUSES))
            .order_by(desc(Job.created_at))
            .options(defer(Job.logs), defer(Job.result))
        )
        return json.dumps([_serialize(j) for j in result.scalars().all()])


# Declared before /{job_id} so "stream" isn't parsed as a job id.
@router.get("/stream")
async def stream_jobs(_: str = Depends(require_auth)):
    """Server-Sent Events stream of the active (pending/running) jobs.

    Sends an `event: jobs` snapshot on connect and again whenever the
    `jobs_changed` trigger NOTIFYs (job created/deleted, status or
    current_node changed), with keep-alive comments in between. Notifications
    that arrive together are coalesced into one snapshot. The listener
    subscribes before the first snapshot is read, so no change is missed.
    """

    async def event_gen():
        conn = await asyncpg.connect(plain_dsn(os.environ["DATABASE_URL"]))
        changed = asyncio.Event()

        def on_notify(_conn, _pid, _ch, _payload):
            changed.set()

        try:
            await conn.add_listener(JOBS_CHANNEL, on_notify)
            try:
                while True:
                    changed.clear()
                    yield f"event: jobs\ndata: {await _active_jobs_payload()}\n\n"
                    while True:
                        try:
                            await asyncio.wait_for(changed.wait(), timeout=_KEEPALIVE_SECONDS)
                            break
                        except asyncio.TimeoutError:
                            yield ": keep-alive\n\n"
            finally:
                await conn.remove_listener(JOBS_CHANNEL, on_notify)
        finally:
            await conn.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{job_id}")
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Get a single job including its result JSONB."""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _serialize(job, include_result=True)


@router.get("/{job_id}/logs")
async def get_job_logs(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Return the captured log output for a job."""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"logs": job.logs}


@router.get("/{job_id}/events")
async def stream_job_events(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_auth),
):
    """Server-Sent Events stream of a job's live pipeline log.

    Replays Job.logs on connect, then forwards live NOTIFY events with seq > k
    (the number of newline-completed lines already covered by the replay).

    Independently of the `done` NOTIFY, the job's `status` column is polled
    periodically via the same dedicated asyncpg connection used for LISTEN:
    if the publisher's own DB connection never came up (see LogPublisher's
    defensive connect-failure handling), no `done` NOTIFY will ever be sent,
    and this fallback is what keeps the stream from hanging forever.
    Whichever signal (NOTIFY or poll) observes a terminal status first wins
    and closes the stream.

    Only a minimal existence check is done here (via the injected session);
    the replay snapshot and status are read AFTER the listener subscribes
    (inside event_gen, via the dedicated asyncpg connection), so nothing
    published during setup is lost and the SQLAlchemy session isn't held
    open for the life of the stream.
    """
    exists = await db.scalar(select(Job.id).where(Job.id == job_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="Job not found")

    # Release the pooled connection back to the pool now: FastAPI won't tear
    # down this yield-based dependency until the whole StreamingResponse
    # finishes sending, so without this the session (and its checked-out
    # pool connection) would otherwise be held open for the SSE stream's
    # entire lifetime. event_gen() below never touches `db` again -- the
    # replay fetch and status poll already go through the dedicated asyncpg
    # `conn`. The dependency's own generator-close call later becomes a
    # no-op on an already-closed session, which is safe.
    await db.close()

    channel = channel_for(job_id)

    async def event_gen():
        conn = await asyncpg.connect(plain_dsn(os.environ["DATABASE_URL"]))
        q: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def on_notify(_conn, _pid, _ch, payload):
            loop.call_soon_threadsafe(q.put_nowait, payload)

        try:
            # Subscribe FIRST so nothing published during setup is lost.
            await conn.add_listener(channel, on_notify)
            try:
                # Only now (listener is live) read the replay snapshot and
                # status, via the same dedicated conn used for LISTEN.
                row = await conn.fetchrow("SELECT logs, status FROM jobs WHERE id = $1", job_id)
                if row is None:
                    # Job was deleted between the existence check and here.
                    yield f"data: {json.dumps({'replay': ''})}\n\n"
                    return

                replay = row["logs"] or ""
                k = count_completed_lines(replay)
                terminal_at_connect = row["status"] in _TERMINAL_STATUSES
                status_at_connect = row["status"]

                # Replay snapshot, then live with seq > k.
                yield f"data: {json.dumps({'replay': replay})}\n\n"
                if terminal_at_connect:
                    yield f"event: done\ndata: {json.dumps({'done': True, 'status': status_at_connect})}\n\n"
                    return

                last_keepalive = time.monotonic()
                while True:
                    try:
                        payload = await asyncio.wait_for(q.get(), timeout=_POLL_SECONDS)
                    except asyncio.TimeoutError:
                        # No NOTIFY arrived within the poll window. Independently
                        # check whether the job has already gone terminal (e.g.
                        # the publisher's connection never came up, so `done`
                        # will never be NOTIFYd) before deciding whether to send
                        # a keep-alive comment and keep waiting. Uses the same
                        # dedicated conn as LISTEN — no SQLAlchemy session is
                        # held open for the stream's lifetime.
                        current_status = await conn.fetchval("SELECT status FROM jobs WHERE id = $1", job_id)
                        if current_status in _TERMINAL_STATUSES:
                            yield f"event: done\ndata: {json.dumps({'done': True, 'status': current_status})}\n\n"
                            return

                        now = time.monotonic()
                        if now - last_keepalive >= _KEEPALIVE_SECONDS:
                            yield ": keep-alive\n\n"
                            last_keepalive = now
                        continue

                    obj = json.loads(payload)
                    if obj.get("done"):
                        yield f"event: done\ndata: {payload}\n\n"
                        return
                    if obj.get("seq", 0) > k:
                        yield f"data: {payload}\n\n"
            finally:
                await conn.remove_listener(channel, on_notify)
        finally:
            await conn.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/{job_id}", status_code=204)
async def delete_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Remove a job from the queue. Rejects jobs the worker currently has in flight."""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="Cannot delete a running job")
    await db.delete(job)
    await db.commit()


@router.post("/{job_id}/publish")
async def publish_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Publish a completed job to Ghost CMS."""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status != "completed":
        raise HTTPException(status_code=409, detail="Only completed jobs can be published")
    if not job.result:
        raise HTTPException(status_code=409, detail="Job has no result to publish")

    from agentic.nodes.publisher import publisher_node
    from api.sites import ghost_run_config
    state_updates = publisher_node(job.result, ghost_run_config(job.site))

    if state_updates.get("publication_status") == "failed":
        raise HTTPException(status_code=502, detail=state_updates.get("errors", ["Ghost publish failed"])[-1])

    job.status = "published"
    job.result = {**job.result, **state_updates}
    await db.commit()
    return {"url": state_updates.get("ghost_post_url"), "post_id": state_updates.get("ghost_post_id")}


@router.post("/{job_id}/retry", status_code=201)
async def retry_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Re-queue a failed job as a new pending job."""
    original = await db.get(Job, job_id)
    if not original:
        raise HTTPException(status_code=404, detail="Job not found")
    if original.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried")

    new_job = Job(
        site_id=original.site_id,
        topic=original.topic,
        tone=original.tone,
        word_count=original.word_count,
        instructions=original.instructions,
        session_notes=original.session_notes,
        status="pending",
    )
    db.add(new_job)
    await db.commit()
    await db.refresh(new_job)
    return _serialize(new_job)
