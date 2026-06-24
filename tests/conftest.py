"""Pytest configuration for MemOS tests."""

import pytest


@pytest.fixture
def temp_project(tmp_path):
    """Create a temporary project directory for testing."""
    project = tmp_path / "test_project"
    project.mkdir()

    # Create some test files
    (project / "main.py").write_text(
        "def hello():\n    return 'hello'\n\n"
        "def add(a, b):\n    return a + b\n"
    )
    (project / "utils.py").write_text(
        "async def fetch(url: str) -> str:\n"
        "    # Simulate async fetch\n"
        "    return f'Fetched: {url}'\n"
    )
    (project / "config.json").write_text('{"name": "test", "version": "1.0"}')

    tests_dir = project / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_main.py").write_text(
        "from main import hello, add\n\n"
        "def test_hello():\n    assert hello() == 'hello'\n\n"
        "def test_add():\n    assert add(1, 2) == 3\n"
    )

    return project
