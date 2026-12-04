"""Publishing goes to the site whose credentials are passed in, never to env defaults."""
import json
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from agentic.nodes.publisher import publisher_node
from agentic.tools.ghost_cms import GhostCMSTool

KEY = "6489abc:" + "ab" * 32
GHOST = {"api_url": "https://boralio.example", "api_key": KEY, "author_id": "author-9"}
STATE = {"final_content": "# Title\n\nBody", "seo_title": "Title", "tags": ["ai"]}


def _ok_response():
    resp = MagicMock(status_code=201)
    resp.json.return_value = {"posts": [{"id": "p1", "url": "https://boralio.example/p1", "status": "draft"}]}
    return resp


def test_ghost_tool_requires_explicit_credentials():
    with pytest.raises(ValidationError):
        GhostCMSTool()


def test_ghost_tool_posts_to_given_site():
    tool = GhostCMSTool(api_url="https://boralio.example", api_key=KEY, author_id="author-9")
    with patch("agentic.tools.ghost_cms.requests.post", return_value=_ok_response()) as post:
        out = json.loads(tool._run(json.dumps({"title": "T", "content": "B", "tags": []})))
    assert out["success"] is True
    assert post.call_args[0][0].startswith("https://boralio.example/ghost/api/admin/posts/")
    assert post.call_args[1]["json"]["posts"][0]["authors"] == ["author-9"]


def test_publisher_uses_site_from_config(tmp_path, monkeypatch):
    monkeypatch.setattr("agentic.nodes.publisher.Config.OUTPUT_DIR", str(tmp_path))
    with patch("agentic.tools.ghost_cms.requests.post", return_value=_ok_response()) as post:
        out = publisher_node(STATE, {"configurable": {"ghost": GHOST}})
    assert out["ghost_post_url"] == "https://boralio.example/p1"
    assert post.call_args[0][0].startswith("https://boralio.example/")


def test_publisher_without_site_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setattr("agentic.nodes.publisher.Config.OUTPUT_DIR", str(tmp_path))
    with patch("agentic.tools.ghost_cms.requests.post") as post:
        out = publisher_node(STATE, {"configurable": {}})
    post.assert_not_called()
    assert out["publication_status"] == "failed"
    assert "No Ghost site configured" in out["errors"][-1]


def test_langgraph_passes_site_config_to_publisher(tmp_path, monkeypatch):
    """The real graph runtime hands config["configurable"]["ghost"] to the node."""
    from langgraph.graph import StateGraph, START, END
    from agentic.state import BlogState

    monkeypatch.setattr("agentic.nodes.publisher.Config.OUTPUT_DIR", str(tmp_path))
    g = StateGraph(BlogState)
    g.add_node("publisher", publisher_node)
    g.add_edge(START, "publisher")
    g.add_edge("publisher", END)
    with patch("agentic.tools.ghost_cms.requests.post", return_value=_ok_response()) as post:
        out = g.compile().invoke(STATE, {"configurable": {"ghost": GHOST}})
    assert out["ghost_post_url"] == "https://boralio.example/p1"
    assert post.call_args[0][0].startswith("https://boralio.example/")
