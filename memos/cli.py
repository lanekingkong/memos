"""
MemOS CLI - Command-line interface for MemOS operations.

Usage:
    memos ingest <project_path>              # Index project into knowledge graph
    memos compress <content>                 # Compress context
    memos extract-skills <project_path>      # Auto-generate skills
    memos recall <query> <project_path>      # Query knowledge graph
    memos report <project_path>              # Generate project report
    memos mcp                                # Start MCP server
    memos --version                          # Show version
    memos --help                             # Show help
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

import click


@click.group()
@click.version_option(
    version=__import__("memos").__version__,
    prog_name="memos",
)
def cli() -> None:
    """MemOS - Universal AI Agent Memory & Context Operating System.

    Persistent memory layer for AI agents. Never lose context again.
    """
    pass


@cli.command()
@click.argument("project_path", type=click.Path(exists=True))
@click.option("--data-dir", default=".memos", help="MemOS data directory")
def ingest(project_path: str, data_dir: str) -> None:
    """Index a project into the MemOS knowledge graph."""
    from memos.core.engine import MemOSEngine
    from memos.config import MemOSConfig

    config = MemOSConfig(
        project_path=project_path,
        data_dir=str(Path(project_path) / data_dir),
    )

    async def _run() -> None:
        engine = MemOSEngine(project_path=project_path, config=config)
        stats = await engine.ingest()
        click.echo(json.dumps(stats, indent=2, ensure_ascii=False))
        await engine.close()

    asyncio.run(_run())


@cli.command()
@click.argument("content")
@click.option("--type", "content_type", help="Content type: json, code, text, log, markdown")
def compress(content: str, content_type: Optional[str]) -> None:
    """Compress context to reduce token usage."""
    from memos.core.engine import MemOSEngine
    from memos.config import MemOSConfig

    config = MemOSConfig(project_path=".")

    async def _run() -> None:
        engine = MemOSEngine(project_path=".", config=config)
        result = await engine.compress(content, content_type=content_type)
        click.echo(f"Original: {result.original_tokens} tokens")
        click.echo(f"Compressed: {result.compressed_tokens} tokens")
        click.echo(f"Savings: {result.savings_percent}%")
        click.echo(f"Algorithm: {result.algorithm}")
        click.echo(f"\n{result.compressed[:2000]}")

    asyncio.run(_run())


@cli.command()
@click.argument("project_path", type=click.Path(exists=True))
@click.option("--output-dir", default=None, help="Output directory for skills")
@click.option("--format", "fmt", default="claude", help="Output format: claude, universal")
def extract_skills(project_path: str, output_dir: Optional[str], fmt: str) -> None:
    """Auto-extract AI agent skills from project codebase."""
    from memos.core.engine import MemOSEngine
    from memos.config import MemOSConfig

    config = MemOSConfig(project_path=project_path)

    async def _run() -> None:
        engine = MemOSEngine(project_path=project_path, config=config)
        await engine.ingest()
        skills = await engine.extract_skills()

        exported = await engine.extractor.export_skills(
            skills,
            output_dir=output_dir,
            format=fmt,
        )

        click.echo(f"Extracted {len(skills)} skills:")
        for skill in skills:
            click.echo(f"  - {skill.name} ({skill.category}, {skill.confidence:.0%} confidence)")

        click.echo(f"\nSkills exported to: {output_dir or '.claude/skills'}")
        for f in exported:
            click.echo(f"  {f}")

        await engine.close()

    asyncio.run(_run())


@cli.command()
@click.argument("query")
@click.argument("project_path", type=click.Path(exists=True))
@click.option("--top-k", default=10, help="Number of results")
@click.option("--type", "node_type", default=None, help="Filter by node type")
def recall(query: str, project_path: str, top_k: int, node_type: Optional[str]) -> None:
    """Recall relevant knowledge from past sessions."""
    from memos.core.engine import MemOSEngine
    from memos.config import MemOSConfig

    config = MemOSConfig(project_path=project_path)

    async def _run() -> None:
        engine = MemOSEngine(project_path=project_path, config=config)
        await engine.ingest()

        results = await engine.recall(query, top_k=top_k)

        click.echo(f"Results for: {query}\n")
        for i, node in enumerate(results, 1):
            click.echo(f"{i}. [{node.type}] {node.title}")
            click.echo(f"   {node.content[:200]}")
            click.echo()

        await engine.close()

    asyncio.run(_run())


@cli.command()
@click.argument("project_path", type=click.Path(exists=True))
@click.option("--output", "-o", default=None, help="Output file for report (JSON)")
def report(project_path: str, output: Optional[str]) -> None:
    """Generate comprehensive project intelligence report."""
    from memos.core.engine import MemOSEngine
    from memos.config import MemOSConfig

    config = MemOSConfig(project_path=project_path)

    async def _run() -> None:
        engine = MemOSEngine(project_path=project_path, config=config)
        await engine.ingest()
        data = await engine.generate_report()

        if output:
            Path(output).write_text(
                json.dumps(data, indent=2, ensure_ascii=False)
            )
            click.echo(f"Report saved to: {output}")
        else:
            click.echo(json.dumps(data, indent=2, ensure_ascii=False))

        await engine.close()

    asyncio.run(_run())


@cli.command()
@click.option("--port", default=None, help="Port for SSE transport (optional)")
@click.option("--stdio", "use_stdio", is_flag=True, default=True, help="Use stdio transport")
def mcp(port: Optional[int], use_stdio: bool) -> None:
    """Start MemOS MCP server."""
    if port:
        click.echo(f"Starting MemOS MCP server on port {port}...")
        # SSE transport not yet implemented, use stdio
        click.echo("SSE transport not yet available. Use --stdio instead.")
        return

    from memos.mcp.server import MemOSMCPServer

    click.echo("MemOS MCP Server starting...", err=True)
    asyncio.run(MemOSMCPServer.run_stdio())


@cli.command()
def version() -> None:
    """Show detailed version information."""
    import platform

    click.echo(f"MemOS version: {__import__('memos').__version__}")
    click.echo(f"Python: {platform.python_version()}")
    click.echo(f"Platform: {platform.platform()}")

    # Check optional dependencies
    deps = {
        "chromadb": False,
        "networkx": False,
        "tiktoken": False,
        "tree-sitter": False,
        "PyYAML": False,
    }
    for dep in deps:
        try:
            __import__(dep.replace("-", "_"))
            deps[dep] = True
        except ImportError:
            pass

    click.echo("\nDependencies:")
    for dep, available in deps.items():
        status = "✓" if available else "✗ (optional)"
        click.echo(f"  {dep}: {status}")


def main() -> None:
    """Entry point for the 'memos' command."""
    cli()


if __name__ == "__main__":
    main()
