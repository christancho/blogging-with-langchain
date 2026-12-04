import pytest
import pytest_asyncio
from contextlib import asynccontextmanager
from unittest.mock import patch, MagicMock
from sqlalchemy.ext.asyncio import AsyncSession
from api.models import Job, Settings
from api.auth import hash_password


@pytest_asyncio.fixture
async def seeded_settings(db):
    s = Settings(password_hash=hash_password("testpass"))
    db.add(s)
    await db.commit()
    return s


def make_session_factory(db: AsyncSession):
    """Return a session factory that always yields the same session.

    This allows _run_job (which opens its own sessions) to share the test
    transaction so it can see rows written by the test's ``db`` session.
    """
    @asynccontextmanager
    async def _factory():
        yield db

    class _FakeSessionmaker:
        def __call__(self):
            return _factory()

    return _FakeSessionmaker()


async def test_run_job_sets_running_then_completed(db, seeded_settings):
    """Worker marks job running then completed with result."""
    job = Job(topic="LangChain guide", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    fake_state = {"article_content": "Full article here", "seo_title": "LangChain Guide", "approval_status": "approved"}

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": fake_state}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    await db.refresh(job)
    assert job.status == "completed"
    assert job.result is not None
    assert job.completed_at is not None
    assert job.error is None


async def test_run_job_sets_failed_on_exception(db, seeded_settings):
    """Worker catches exceptions and marks job failed."""
    job = Job(topic="Failing topic", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.side_effect = RuntimeError("API timeout")

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    await db.refresh(job)
    assert job.status == "failed"
    assert "API timeout" in job.error
    assert job.completed_at is not None


async def test_run_job_updates_current_node(db, seeded_settings):
    """Worker writes current_node to DB after each LangGraph step."""
    job = Job(topic="Multi-step topic", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([
        {"research": {"research_summary": "Research done"}},
        {"writer": {"article_content": "Article written"}},
    ])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    await db.refresh(job)
    assert job.current_node is None  # cleared after completion
    assert job.status == "completed"


async def test_run_job_applies_llm_settings_from_db(db, seeded_settings):
    """Worker reads llm_node_settings and llm_model from Settings and applies to Config."""
    from sqlalchemy import select
    result = await db.execute(select(Settings))
    s = result.scalar_one()
    s.llm_node_settings = {"writer": {"effort": "max"}}
    s.llm_model = "openai/gpt-4o"
    await db.commit()

    job = Job(topic="Test topic", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        with patch("api.worker.Config") as mock_config:
            from api.worker import _run_job
            session_factory = make_session_factory(db)
            await _run_job(job.id, session_factory)

    assert mock_config.NODE_LLM_SETTINGS == {"writer": {"effort": "max"}}
    assert mock_config.OPENROUTER_MODEL == "openai/gpt-4o"


async def test_run_job_uses_default_config_when_no_settings(db):
    """Worker leaves Config unchanged when no Settings row exists."""
    import agentic.config as config_module

    job = Job(topic="Test topic", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    original_nodes = config_module.Config.NODE_LLM_SETTINGS
    original_model = config_module.Config.OPENROUTER_MODEL

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    assert config_module.Config.NODE_LLM_SETTINGS is original_nodes
    assert config_module.Config.OPENROUTER_MODEL == original_model


async def test_run_job_passes_session_notes_to_graph(db, seeded_settings):
    """Worker strips session_notes and passes them into the initial graph state."""
    job = Job(topic="Session topic", tone="informative", word_count=3500, status="pending",
              session_notes="  ## Goal\nShip it  \n")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    initial_state = mock_graph.stream.call_args[0][0]
    assert initial_state["session_notes"] == "## Goal\nShip it"


async def test_run_job_whitespace_session_notes_become_empty(db, seeded_settings):
    """Whitespace-only session_notes become an empty string in the initial state."""
    job = Job(topic="Session topic", tone="informative", word_count=3500, status="pending",
              session_notes="   \n ")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    initial_state = mock_graph.stream.call_args[0][0]
    assert initial_state["session_notes"] == ""


async def test_run_job_absent_session_notes_become_empty(db, seeded_settings):
    """A job with no session_notes (NULL) yields an empty string, never None."""
    job = Job(topic="Session topic", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        session_factory = make_session_factory(db)
        await _run_job(job.id, session_factory)

    initial_state = mock_graph.stream.call_args[0][0]
    assert initial_state["session_notes"] == ""


async def test_run_job_prints_per_step_models(db, seeded_settings, capsys):
    """Worker banner lists per-step model overrides from Config.get_llm_info()."""
    job = Job(topic="T", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])
    info = {"primary": {"provider": "openrouter", "model": "a/default"}, "node_models": {"writer": "a/opus"}}

    with patch("api.worker.create_blog_graph", return_value=mock_graph), \
            patch("api.worker.Config.get_llm_info", return_value=info):
        from api.worker import _run_job
        await _run_job(job.id, make_session_factory(db))

    out = capsys.readouterr().out
    assert "Per-step models:\n  writer: a/opus" in out


async def test_run_job_passes_site_credentials_via_config_not_state(db, seeded_settings):
    """The job's site creds reach the graph via config and never land in job.result."""
    from tests.api.conftest import add_site, TEST_GHOST_KEY
    site = await add_site(db, "boralio", url="https://cms.boralio.test", is_default=False)
    job = Job(topic="Site topic", tone="informative", word_count=3500, status="pending", site_id=site.id)
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        await _run_job(job.id, make_session_factory(db))

    config = mock_graph.stream.call_args[0][1]
    assert config["configurable"]["ghost"] == {
        "api_url": "https://cms.boralio.test", "api_key": TEST_GHOST_KEY, "author_id": "author-1",
    }
    await db.refresh(job)
    assert job.status == "completed"
    assert TEST_GHOST_KEY not in str(job.result)
    assert TEST_GHOST_KEY not in (job.logs or "")


async def test_run_job_without_site_passes_no_credentials(db, seeded_settings):
    job = Job(topic="Old job", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.flush()

    mock_graph = MagicMock()
    mock_graph.stream.return_value = iter([{"writer": {"article_content": "done"}}])

    with patch("api.worker.create_blog_graph", return_value=mock_graph):
        from api.worker import _run_job
        await _run_job(job.id, make_session_factory(db))

    assert mock_graph.stream.call_args[0][1]["configurable"]["ghost"] is None
