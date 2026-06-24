# Contributing to MemOS

Contributions are welcome! Here's how to get started.

## Development Setup

```bash
git clone https://github.com/lanekingkong/memos.git
cd memos
pip install -e ".[dev]"
```

## Project Structure

```
memos/
├── memos/
│   ├── __init__.py          # Package exports
│   ├── config.py            # Configuration classes
│   ├── cli.py               # CLI entry point
│   ├── core/
│   │   ├── __init__.py
│   │   └── engine.py        # MemOSEngine orchestrator
│   ├── compress/
│   │   ├── __init__.py
│   │   └── router.py        # ContentRouter + compression algorithms
│   ├── graph/
│   │   ├── __init__.py
│   │   └── knowledge.py     # MemGraphEngine + knowledge graph
│   ├── skills/
│   │   ├── __init__.py
│   │   └── extractor.py     # SkillExtractor + skill templates
│   ├── bus/
│   │   ├── __init__.py
│   │   └── shared.py        # CrossAgentBus + shared context
│   └── mcp/
│       ├── __init__.py
│       └── server.py        # MemOSMCPServer + MCP tools
├── tests/
│   ├── __init__.py
│   └── test_core.py
├── docs/
│   ├── README.md
│   ├── 5W1H.md
│   ├── API.md
│   ├── MCP.md
│   ├── COMPRESSION.md
│   └── ARCHITECTURE.md
├── pyproject.toml
├── LICENSE
├── README.md
└── .gitignore
```

## Code Standards

- Type hints required for all public functions
- Google-style docstrings
- ruff and mypy pass without errors
- Test coverage for new code

## Running Tests

```bash
pytest
pytest --cov=memos --cov-report=term-missing
```

## Before Submitting

1. Run `ruff check .` and fix all issues
2. Run `mypy memos/` and fix type errors
3. Run `pytest` and ensure all tests pass
4. Update documentation if adding features
5. Add entry to CHANGELOG.md

## Pull Request Process

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a PR with a clear description
5. Wait for review

## Adding New Compression Algorithm

1. Add handler in `memos/compress/router.py` `ContentRouter._compress_*()`
2. Add content type detection in `_detect_type()`
3. Update `ContentType` enum if needed
4. Add tests in `tests/test_core.py`
5. Update `docs/COMPRESSION.md`
