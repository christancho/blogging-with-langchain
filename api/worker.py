import asyncio
import io
import logging
import os
import sys
import threading
from collections.abc import Callable
from datetime import datetime, timezone

# Ensure the repo root is on sys.path so graph.py can be imported
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from agentic.graph import create_blog_graph  # noqa: E402 — must come after sys.path setup
from agentic.config import Config  # noqa: E402 — must come after sys.path setup
from sqlalchemy import select  # noqa: E402 — must come after sys.path setup
from api.pg_dsn import async_dsn, plain_dsn  # noqa: E402
from api.log_stream import LogPublisher  # noqa: E402

logger = logging.getLogger(__name__)


class TeeWriter:
    """Writes to both real stdout and an internal buffer for pipeline log capture.

    When `on_line` is provided, each completed (newline-terminated) line is
    emitted via on_line(seq, line) with a per-writer monotonic seq starting at 1.
    """

    def __init__(self, real_stdout, on_line: Callable[[int, str], None] | None = None):
        self._real = real_stdout
        self._buf = io.StringIO()
        self._on_line = on_line
        self._seq = 0
        self._pending = ""  # partial line not yet newline-terminated

    def write(self, text: str) -> int:
        self._real.write(text)
        self._buf.write(text)
        if self._on_line is not None:
            self._pending += text
            while "\n" in self._pending:
                line, self._pending = self._pending.split("\n", 1)
                self._seq += 1
                try:
                    self._on_line(self._seq, line)
                except Exception as e:  # never let publishing break the pipeline
                    self._real.write(f"[log-stream] on_line error (non-fatal): {e}\n")
        return len(text)

    def flush(self) -> None:
        self._real.flush()

    def getvalue(self) -> str:
        return self._buf.getvalue()

    def __getattr__(self, name: str):
        return getattr(self._real, name)


def start_worker() -> threading.Thread:
    """Start the background worker as a daemon thread.

    Returns:
        The started daemon thread running the worker loop.
    """
    t = threading.Thread(target=_worker_thread, daemon=True, name="blog-worker")
    t.start()
    logger.info("Background worker thread started")
    return t


def _worker_thread() -> None:
    """Entry point for the worker daemon thread; runs the async loop."""
    asyncio.run(_worker_loop())


async def _worker_loop() -> None:
    """Poll for pending jobs every 5 seconds and execute them."""
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from api.models import Job

    engine = create_async_engine(async_dsn(os.environ["DATABASE_URL"]))
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    while True:
        try:
            async with session_factory() as db:
                result = await db.execute(
                    select(Job)
                    .where(Job.status == "pending")
                    .order_by(Job.created_at)
                    .limit(1)
                )
                job = result.scalar_one_or_none()

            if job:
                await _run_job(job.id, session_factory)
            else:
                await asyncio.sleep(5)
        except Exception as e:
            logger.error(f"Worker loop error: {e}", exc_info=True)
            await asyncio.sleep(5)


async def _run_job(job_id, session_factory) -> None:
    """Execute one LangGraph job, updating DB state at each step.

    Args:
        job_id: UUID of the Job row to execute.
        session_factory: SQLAlchemy async_sessionmaker used to open DB sessions.
    """
    from api.models import Job, Settings

    try:
        async with session_factory() as db:
            job = await db.get(Job, job_id)
            if not job:
                logger.error(f"Job {job_id} not found in DB, skipping")
                return
            job.status = "running"
            job.started_at = datetime.now(timezone.utc)
            await db.commit()
            topic = job.topic
            tone = job.tone
            word_count = job.word_count
            instructions = job.instructions or ""
            session_notes = (job.session_notes or "").strip()
            from api.sites import ghost_run_config
            run_config = ghost_run_config(job.site)

            settings_result = await db.execute(select(Settings))
            settings = settings_result.scalar_one_or_none()
            auto_publish = True
            if settings:
                Config.OPENROUTER_MODEL = settings.llm_model
                Config.NODE_LLM_SETTINGS = settings.llm_node_settings
                auto_publish = settings.auto_publish_to_ghost
                # Safe: worker processes one job at a time; concurrent jobs would need a lock here
                logger.info(f"LLM settings from DB: model={settings.llm_model}, node overrides={settings.llm_node_settings}")
    except Exception as e:
        logger.error(f"Job {job_id} failed to start: {e}", exc_info=True)
        try:
            async with session_factory() as db:
                job = await db.get(Job, job_id)
                if job:
                    job.status = "failed"
                    job.error = str(e)
                    job.completed_at = datetime.now(timezone.utc)
                    await db.commit()
        except Exception:
            logger.error(f"Could not mark job {job_id} as failed after startup error")
        return

    tee = None
    publisher = None
    flush_stop = threading.Event()

    def _start_log_flusher(tee_ref, jid, sf):
        """Background thread that flushes the log buffer to DB every 2 seconds.

        graph.stream() is synchronous and blocks the asyncio loop for the full
        duration of each node, so in-flight logs would not reach the DB until
        the node completes.  This thread runs its own asyncio event loop so it
        can write to the DB independently.
        """
        import asyncio as _asyncio
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker as _sm

        async def flush_loop():
            engine = create_async_engine(async_dsn(os.environ["DATABASE_URL"]))
            Session = _sm(engine, expire_on_commit=False)
            try:
                while not flush_stop.is_set():
                    flush_stop.wait(2.0)
                    current = tee_ref.getvalue()
                    if not current:
                        continue
                    try:
                        async with Session() as db:
                            job = await db.get(Job, jid)
                            if job:
                                job.logs = current
                                await db.commit()
                    except Exception as flush_err:
                        logger.debug(f"Log flush error (non-fatal): {flush_err}")
            finally:
                await engine.dispose()

        _asyncio.run(flush_loop())

    try:
        publisher = LogPublisher(job_id, plain_dsn(os.environ["DATABASE_URL"]))
        publisher.start()
        tee = TeeWriter(sys.stdout, on_line=publisher.publish)
        sys.stdout = tee

        print("=" * 80)
        print("BLOG GENERATION SYSTEM")
        print("=" * 80)
        llm_info = Config.get_llm_info()
        if "primary" in llm_info:
            print(f"Primary LLM:       {llm_info['primary']['provider']} ({llm_info['primary']['model']})")
        if llm_info.get("node_models"):
            print("Per-step models:")
            for node, model in llm_info["node_models"].items():
                print(f"  {node}: {model}")
        print(f"Topic:             {topic}")
        print(f"Tone:              {tone}")
        print(f"Target Word Count: {word_count}")
        print(f"Instructions:      {instructions[:80] + '...' if instructions and len(instructions) > 80 else instructions or '(none)'}")
        print(f"Session notes:     {f'{len(session_notes):,} chars' if session_notes else '(none)'}")
        print(f"LangSmith Tracing: {'ENABLED (Project: ' + Config.LANGCHAIN_PROJECT + ')' if Config.is_langsmith_enabled() else 'DISABLED'}")
        print("=" * 80)

        flush_thread = threading.Thread(
            target=_start_log_flusher,
            args=(tee, job_id, session_factory),
            daemon=True,
            name="log-flusher",
        )
        flush_thread.start()

        graph = create_blog_graph()
        initial_state = {
            "topic": topic,
            "tone": tone,
            "word_count_target": word_count,
            "instructions": instructions,
            "session_notes": session_notes,
            "auto_publish_to_ghost": auto_publish,
        }
        accumulated: dict = dict(initial_state)

        for chunk in graph.stream(initial_state, run_config):
            node_name = next(iter(chunk))
            accumulated.update(chunk[node_name])

            async with session_factory() as db:
                job = await db.get(Job, job_id)
                if not job:
                    logger.info(f"Job {job_id} was removed during execution, stopping worker")
                    flush_stop.set()
                    publisher.stop("failed")
                    return
                job.current_node = node_name
                job.logs = tee.getvalue()
                await db.commit()

        if Config.is_langsmith_enabled():
            try:
                from agentic.tools import get_latest_run_cost, format_langsmith_cost_report
                cost_info = get_latest_run_cost(Config.LANGCHAIN_PROJECT)
                if cost_info:
                    print(format_langsmith_cost_report(cost_info))
            except Exception as cost_err:
                print(f"⚠️  Could not fetch cost data: {cost_err}")

        flush_stop.set()

        async with session_factory() as db:
            job = await db.get(Job, job_id)
            job.status = "completed"
            job.result = accumulated
            job.current_node = None
            job.logs = tee.getvalue()
            job.completed_at = datetime.now(timezone.utc)
            await db.commit()

        publisher.stop("completed")

        logger.info(f"Job {job_id} completed successfully")

    except Exception as e:
        flush_stop.set()
        if publisher is not None:
            publisher.stop("failed")
        logger.error(f"Job {job_id} failed: {e}", exc_info=True)
        async with session_factory() as db:
            job = await db.get(Job, job_id)
            job.status = "failed"
            job.error = str(e)
            job.current_node = None
            job.completed_at = datetime.now(timezone.utc)
            if tee is not None:
                job.logs = tee.getvalue()
            await db.commit()
    finally:
        if tee is not None:
            sys.stdout = tee._real
