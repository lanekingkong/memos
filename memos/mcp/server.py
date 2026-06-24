"""
MemOS MCP Server - Model Context Protocol server integration.

Exposes MemOS capabilities as MCP tools that any MCP-compatible client
(Claude Desktop, Codex CLI, Cursor, Continue, etc.) can use.

Tools exposed:
    - memos_remember: Persist session context
    - memos_recall: Query knowledge graph
    - memos_compress: Compress context
    - memos_extract_skills: Auto-generate skills
    - memos_share: Share context with other agents
    - memos_receive: Receive shared context
    - memos_report: Generate project intelligence report
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from memos.core.engine import MemOSEngine, SessionContext
from memos.config import MemOSConfig

logger = logging.getLogger(__name__)


# ── MCP Tool Definitions ────────────────────────────────────────────

MCP_TOOLS = [
    {
        "name": "memos_remember",
        "description": "Persist the current session context into MemOS knowledge graph for cross-session recall. Use this before ending a session to remember what was learned.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {
                    "type": "string",
                    "description": "Root path of the project",
                },
                "session_summary": {
                    "type": "string",
                    "description": "Summary of what was accomplished in this session",
                },
                "key_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Key files that were created or modified",
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Tags for categorizing this memory",
                },
            },
            "required": ["project_path", "session_summary"],
        },
    },
    {
        "name": "memos_recall",
        "description": "Recall relevant knowledge from past sessions and codebase. Use this to understand what the agent should know but might have forgotten.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural language query about what you want to recall",
                },
                "project_path": {
                    "type": "string",
                    "description": "Root path of the project",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of results to return (default: 10)",
                },
                "node_type": {
                    "type": "string",
                    "description": "Filter by node type: file, function, session_memory, etc.",
                },
            },
            "required": ["query", "project_path"],
        },
    },
    {
        "name": "memos_compress",
        "description": "Compress context to reduce token usage while preserving semantic meaning. Achieves 60-95% reduction.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The content to compress",
                },
                "content_type": {
                    "type": "string",
                    "enum": ["json", "code", "text", "log", "markdown", "shell_output"],
                    "description": "Type of content for optimal compression",
                },
            },
            "required": ["content"],
        },
    },
    {
        "name": "memos_extract_skills",
        "description": "Auto-extract AI agent skills from the project codebase. Generates SKILL.md files for use with Claude Code, Codex, Cursor, etc.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {
                    "type": "string",
                    "description": "Root path of the project",
                },
                "output_dir": {
                    "type": "string",
                    "description": "Where to write generated skills (default: .claude/skills)",
                },
                "format": {
                    "type": "string",
                    "enum": ["claude", "universal"],
                    "description": "Output format for skills",
                },
            },
            "required": ["project_path"],
        },
    },
    {
        "name": "memos_share",
        "description": "Share context with other AI agents via the CrossAgent Bus.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {
                    "type": "string",
                    "description": "ID of the agent sharing context",
                },
                "topic": {
                    "type": "string",
                    "description": "Topic/category for the shared context",
                },
                "title": {
                    "type": "string",
                    "description": "Title of the shared context",
                },
                "content": {
                    "type": "string",
                    "description": "The context content to share",
                },
                "ttl_seconds": {
                    "type": "integer",
                    "description": "How long this context remains valid (default: 3600s)",
                },
            },
            "required": ["agent_id", "content"],
        },
    },
    {
        "name": "memos_receive",
        "description": "Receive shared context from other agents via the CrossAgent Bus.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {
                    "type": "string",
                    "description": "ID of the agent receiving context",
                },
                "topic": {
                    "type": "string",
                    "description": "Filter by topic (optional)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max messages to receive (default: 50)",
                },
            },
            "required": ["agent_id"],
        },
    },
    {
        "name": "memos_report",
        "description": "Generate a comprehensive project intelligence report including knowledge graph stats, extracted skills, and cross-agent activity.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {
                    "type": "string",
                    "description": "Root path of the project",
                },
            },
            "required": ["project_path"],
        },
    },
]


class MemOSMCPServer:
    """
    MCP Server that wraps MemOSEngine for MCP-compatible clients.

    Implements the Model Context Protocol server specification
    (https://modelcontextprotocol.io) for seamless integration with
    Claude Desktop, Codex CLI, and other MCP clients.

    Usage:
        server = MemOSMCPServer()
        server.register_tools()

        # Process MCP requests
        result = await server.handle_request({
            "method": "tools/call",
            "params": {"name": "memos_recall", "arguments": {...}}
        })
    """

    def __init__(self, config: Optional[MemOSConfig] = None) -> None:
        self.config = config or MemOSConfig()
        self._engines: dict[str, MemOSEngine] = {}

    def _get_engine(self, project_path: str) -> MemOSEngine:
        """Get or create a MemOSEngine for the project."""
        if project_path not in self._engines:
            config = MemOSConfig(
                project_path=project_path,
                data_dir=f"{project_path}/.memos",
            )
            self._engines[project_path] = MemOSEngine(
                project_path=project_path,
                config=config,
            )
        return self._engines[project_path]

    # ── MCP Protocol Handlers ────────────────────────────────────────

    async def handle_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Handle an MCP JSON-RPC request."""
        method = request.get("method", "")
        params = request.get("params", {})
        request_id = request.get("id")

        try:
            if method == "tools/list":
                return self._handle_tools_list()
            elif method == "tools/call":
                result = await self._handle_tool_call(
                    params.get("name", ""),
                    params.get("arguments", {}),
                )
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": result,
                }
            elif method == "initialize":
                return self._handle_initialize()
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {
                        "code": -32601,
                        "message": f"Method not found: {method}",
                    },
                }
        except Exception as e:
            logger.exception(f"Error handling request: {method}")
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": -32000,
                    "message": str(e),
                },
            }

    def _handle_initialize(self) -> dict[str, Any]:
        """Handle MCP initialize request."""
        return {
            "jsonrpc": "2.0",
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {
                    "name": "memos-mcp",
                    "version": __import__("memos").__version__,
                },
                "capabilities": {
                    "tools": {},
                },
            },
        }

    def _handle_tools_list(self) -> dict[str, Any]:
        """List available tools."""
        return {
            "jsonrpc": "2.0",
            "result": {
                "tools": MCP_TOOLS,
            },
        }

    async def _handle_tool_call(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Route tool calls to the appropriate handler."""
        handlers = {
            "memos_remember": self._handle_remember,
            "memos_recall": self._handle_recall,
            "memos_compress": self._handle_compress,
            "memos_extract_skills": self._handle_extract_skills,
            "memos_share": self._handle_share,
            "memos_receive": self._handle_receive,
            "memos_report": self._handle_report,
        }

        handler = handlers.get(name)
        if handler is None:
            raise ValueError(f"Unknown tool: {name}")

        result = await handler(arguments)
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result, indent=2, ensure_ascii=False),
                }
            ],
        }

    async def _handle_remember(self, args: dict) -> dict:
        """Handle memos_remember tool call."""
        project_path = args["project_path"]
        engine = self._get_engine(project_path)

        session = engine.create_session()
        session.add_message("user", args["session_summary"])
        if "key_files" in args:
            session.files_read = args["key_files"]

        memory_id = await engine.remember(session, tags=args.get("tags"))

        return {
            "memory_id": memory_id,
            "project": project_path,
            "status": "persisted",
        }

    async def _handle_recall(self, args: dict) -> dict:
        """Handle memos_recall tool call."""
        project_path = args["project_path"]
        engine = self._get_engine(project_path)

        await engine.ingest()

        results = await engine.recall(
            query=args["query"],
            top_k=args.get("top_k", 10),
        )

        return {
            "query": args["query"],
            "results": [
                {
                    "title": r.title,
                    "type": r.type,
                    "content_preview": r.content[:500],
                    "importance": r.importance,
                }
                for r in results
            ],
        }

    async def _handle_compress(self, args: dict) -> dict:
        """Handle memos_compress tool call."""
        # Create a minimal engine just for compression
        config = MemOSConfig(project_path=".")
        engine = MemOSEngine(project_path=".", config=config)

        result = await engine.compress(
            content=args["content"],
            content_type=args.get("content_type"),
        )

        return {
            "original_tokens": result.original_tokens,
            "compressed_tokens": result.compressed_tokens,
            "savings_percent": result.savings_percent,
            "algorithm": result.algorithm,
            "compressed_content": result.compressed[:5000],
        }

    async def _handle_extract_skills(self, args: dict) -> dict:
        """Handle memos_extract_skills tool call."""
        project_path = args["project_path"]
        engine = self._get_engine(project_path)

        await engine.ingest()
        skills = await engine.extract_skills()

        output_dir = args.get("output_dir")
        exported = await engine.extractor.export_skills(
            skills,
            output_dir=output_dir,
            format=args.get("format", "claude"),
        )

        return {
            "skills_extracted": len(skills),
            "skills": [s.to_dict() for s in skills],
            "exported_files": exported,
        }

    async def _handle_share(self, args: dict) -> dict:
        """Handle memos_share tool call."""
        # Use a shared bus path
        config = MemOSConfig(project_path=".")
        engine = MemOSEngine(project_path=".", config=config)

        from memos.bus.shared import SharedContext

        context = SharedContext(
            agent_id=args["agent_id"],
            topic=args.get("topic", "general"),
            title=args.get("title", ""),
            content=args["content"],
            ttl=args.get("ttl_seconds", 3600),
        )

        message_id = await engine.share(
            args["agent_id"],
            context,
            ttl_seconds=args.get("ttl_seconds", 3600),
        )

        return {
            "message_id": message_id,
            "status": "shared",
        }

    async def _handle_receive(self, args: dict) -> dict:
        """Handle memos_receive tool call."""
        config = MemOSConfig(project_path=".")
        engine = MemOSEngine(project_path=".", config=config)

        contexts = await engine.receive_shared(
            args["agent_id"],
            topic=args.get("topic"),
        )

        return {
            "messages": [
                {
                    "id": c.id,
                    "agent_id": c.agent_id,
                    "topic": c.topic,
                    "title": c.title,
                    "content": c.content[:2000],
                }
                for c in contexts[:args.get("limit", 50)]
            ],
        }

    async def _handle_report(self, args: dict) -> dict:
        """Handle memos_report tool call."""
        project_path = args["project_path"]
        engine = self._get_engine(project_path)

        await engine.ingest()
        return await engine.generate_report()

    # ── Run as stdio MCP Server ──────────────────────────────────────

    @classmethod
    async def run_stdio(cls) -> None:
        """Run the MCP server via stdio (for Claude Desktop integration)."""
        import sys

        server = cls()
        logger.info("MemOS MCP Server starting via stdio...")

        while True:
            try:
                line = sys.stdin.readline()
                if not line:
                    break

                request = json.loads(line.strip())
                response = await server.handle_request(request)

                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()

            except json.JSONDecodeError:
                logger.error("Invalid JSON received")
                continue
            except KeyboardInterrupt:
                break
            except Exception as e:
                logger.exception("Fatal error in MCP server")
                sys.stdout.write(json.dumps({
                    "jsonrpc": "2.0",
                    "error": {"code": -32000, "message": str(e)},
                }) + "\n")
                sys.stdout.flush()


# ── Entry Point ─────────────────────────────────────────────────────

def main() -> None:
    """Entry point for `memos-mcp` command."""
    logging.basicConfig(level=logging.INFO)
    asyncio.run(MemOSMCPServer.run_stdio())


if __name__ == "__main__":
    main()
