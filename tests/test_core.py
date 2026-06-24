"""MemOS test suite."""

import pytest
import asyncio
import tempfile
import os
from pathlib import Path

from memos.config import MemOSConfig
from memos.core.engine import MemOSEngine, SessionContext
from memos.compress.router import ContentRouter, ContentType
from memos.graph.knowledge import MemGraphEngine, KnowledgeNode
from memos.bus.shared import CrossAgentBus, SharedContext
from memos.skills.extractor import SkillExtractor


# ── Config Tests ────────────────────────────────────────────────────

def test_config_defaults():
    """Test default configuration values."""
    config = MemOSConfig()
    assert config.compression.target_savings_ratio == 0.70
    assert config.knowledge_graph.max_nodes == 100_000
    assert config.skill_extraction.skill_format == "claude"


def test_config_from_env(monkeypatch):
    """Test configuration from environment variables."""
    monkeypatch.setenv("MEMOS_DATA_DIR", "/custom/data")
    monkeypatch.setenv("MEMOS_LOG_LEVEL", "DEBUG")

    config = MemOSConfig.from_env()
    assert config.data_dir == "/custom/data"
    assert config.log_level == "DEBUG"


# ── Content Router Tests ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_content_type_detection():
    """Test content type auto-detection."""
    config = MemOSConfig()
    router = ContentRouter(config)

    assert router._detect_type('{"key": "value"}') == ContentType.JSON
    assert router._detect_type("def hello():\n    pass") == ContentType.CODE
    assert router._detect_type("# Heading\n\nSome text") == ContentType.MARKDOWN
    assert router._detect_type("Hello world") == ContentType.TEXT


@pytest.mark.asyncio
async def test_compress_json():
    """Test JSON compression."""
    config = MemOSConfig()
    router = ContentRouter(config)

    json_str = '{\n  "name": "test",\n  "value": 123\n}'
    result = await router.compress(json_str)

    assert result.content_type == ContentType.JSON
    assert result.savings_ratio > 0
    assert len(result.compressed) < len(json_str)


@pytest.mark.asyncio
async def test_compress_code():
    """Test code compression (comment stripping)."""
    config = MemOSConfig()
    router = ContentRouter(config)

    code = """
# This is a comment
def hello():
    \"\"\"Docstring.\"\"\"
    return "hello"  # inline comment
"""
    result = await router.compress(code, content_type="code")

    assert "comment" not in result.compressed.lower()
    assert "def hello" in result.compressed


@pytest.mark.asyncio
async def test_compress_small_content():
    """Test that small content is passed through unchanged."""
    config = MemOSConfig()
    router = ContentRouter(config)

    small = "hi"
    result = await router.compress(small)

    assert result.algorithm == "passthrough"
    assert result.compressed == small


# ── Knowledge Graph Tests ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_graph_add_and_get():
    """Test adding and retrieving knowledge nodes."""
    config = MemOSConfig()
    tmpdir = tempfile.mkdtemp()
    try:
        graph = MemGraphEngine(
            db_path=os.path.join(tmpdir, "test.db"),
            config=config,
        )

        node = KnowledgeNode(
            id="test:hello.py",
            type="file",
            title="hello.py",
            content="print('hello')",
        )
        await graph.add_node(node)

        retrieved = await graph.get_node("test:hello.py")
        assert retrieved is not None
        assert retrieved.title == "hello.py"
        assert retrieved.type == "file"

        await graph.close()
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.mark.asyncio
async def test_graph_search():
    """Test full-text search."""
    config = MemOSConfig()
    tmpdir = tempfile.mkdtemp()
    try:
        graph = MemGraphEngine(
            db_path=os.path.join(tmpdir, "test.db"),
            config=config,
        )

        await graph.add_node(KnowledgeNode(
            id="test:auth.py", type="file", title="auth.py",
            content="def login(): authenticate user with password",
        ))
        await graph.add_node(KnowledgeNode(
            id="test:db.py", type="file", title="db.py",
            content="def connect(): database connection pooling",
        ))

        results = await graph.search("database", top_k=5)
        assert len(results) > 0
        assert any("db" in r.title.lower() for r in results)

        await graph.close()
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── CrossAgent Bus Tests ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_bus_publish_subscribe():
    """Test publish and subscribe on the cross-agent bus."""
    config = MemOSConfig()
    with tempfile.TemporaryDirectory() as tmpdir:
        bus = CrossAgentBus(
            store_path=os.path.join(tmpdir, "bus.db"),
            config=config,
        )

        ctx = SharedContext(
            agent_id="agent_1",
            topic="debug",
            title="Debug Info",
            content="Error in line 42",
        )
        mid = await bus.publish("agent_1", ctx)

        received = await bus.subscribe("agent_2", topic="debug")
        assert len(received) > 0
        assert received[0].content == "Error in line 42"

        await bus.close()


@pytest.mark.asyncio
async def test_bus_agent_registry():
    """Test agent registration and discovery."""
    config = MemOSConfig()
    with tempfile.TemporaryDirectory() as tmpdir:
        bus = CrossAgentBus(
            store_path=os.path.join(tmpdir, "bus.db"),
            config=config,
        )

        await bus.register_agent(
            "claude_1", "claude", ["python", "code-review"]
        )
        await bus.register_agent(
            "gemini_1", "gemini", ["research", "summarize"]
        )

        py_agents = await bus.discover_agents(capability="python")
        assert len(py_agents) == 1
        assert py_agents[0]["agent_id"] == "claude_1"

        await bus.close()


# ── MemOSEngine Tests ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_engine_session():
    """Test engine session creation."""
    config = MemOSConfig(project_path=".")
    engine = MemOSEngine(project_path=".", config=config)

    session = engine.create_session()
    assert session.session_id is not None

    session.add_message("user", "Hello")
    session.add_tool_output("read_file", "File contents here")

    summary = session.get_summary()
    assert summary["message_count"] == 1
    assert summary["tool_output_count"] == 1


@pytest.mark.asyncio
async def test_engine_compress():
    """Test engine compression integration."""
    config = MemOSConfig(project_path=".")
    engine = MemOSEngine(project_path=".", config=config)

    result = await engine.compress('{"a": 1, "b": 2}')
    assert result.savings_ratio > 0


# ── Session Context Tests ───────────────────────────────────────────

def test_session_token_estimation():
    """Test token estimation."""
    session = SessionContext()
    # 100 chars ≈ 25 tokens
    text = "x" * 100
    assert session.estimate_tokens(text) == 25


def test_session_summary():
    """Test session summary generation."""
    session = SessionContext(project_path="/test")
    session.add_message("user", "Test message")
    session.add_tool_output("read", "output")

    summary = session.get_summary()
    assert summary["project_path"] == "/test"
    assert summary["message_count"] == 1
    assert summary["token_count"] > 0
