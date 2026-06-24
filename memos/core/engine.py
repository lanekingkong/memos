"""
MemOS Core Engine - The central orchestrator for all MemOS subsystems.

This module integrates AutoSkill extraction, ContextEngine compression,
MemGraph knowledge persistence, and CrossAgent bus into a unified pipeline.

Architecture inspired by:
    - headroom (Context Router + Multi-algorithm compression)
    - last30days-skill (Multi-source synthesis engine)
    - addyosmani/agent-skills (Production-grade skill workflows)
    - LangChain State of Agent Engineering 2026 (Context as #1 bottleneck)

5W1H Framework:
    WHAT:  Persistent AI agent memory operating system
    WHY:   70%+ agent failures stem from context amnesia; skills rot without automation
    WHO:   Developers, AI engineers, DevOps teams, agent builders
    WHEN:  2026 — the inflection point where context engineering is recognized as critical
    WHERE: Any AI agent runtime (Claude Code, Codex, Cursor, Gemini CLI, Copilot)
    HOW:   Auto-skill extraction → context compression → knowledge graph → cross-agent bus
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from memos.compress.router import ContentRouter, CompressionResult
from memos.graph.knowledge import MemGraphEngine, KnowledgeNode
from memos.skills.extractor import SkillExtractor, ExtractedSkill
from memos.bus.shared import CrossAgentBus, SharedContext
from memos.config import MemOSConfig

logger = logging.getLogger(__name__)


@dataclass
class SessionContext:
    """Represents a single agent session's accumulated context."""

    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    project_path: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)
    tool_outputs: list[dict[str, Any]] = field(default_factory=list)
    files_read: list[str] = field(default_factory=list)
    skills_loaded: list[str] = field(default_factory=list)
    token_count: int = 0
    compression_savings: float = 0.0
    created_at: float = field(default_factory=time.time)

    def estimate_tokens(self, text: str) -> int:
        """Rough token estimation using 4 chars ≈ 1 token heuristic."""
        return max(1, len(text) // 4)

    def add_message(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})
        self.token_count += self.estimate_tokens(content)

    def add_tool_output(self, tool_name: str, output: str) -> None:
        self.tool_outputs.append({"tool": tool_name, "output": output})
        self.token_count += self.estimate_tokens(output)

    def get_summary(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "project_path": self.project_path,
            "message_count": len(self.messages),
            "tool_output_count": len(self.tool_outputs),
            "files_read_count": len(self.files_read),
            "token_count": self.token_count,
            "compression_savings_pct": round(self.compression_savings * 100, 1),
        }


class MemOSEngine:
    """
    The central MemOS engine that orchestrates all subsystems.

    Usage:
        engine = MemOSEngine(project_path="./my-project")
        engine.ingest()                    # Index codebase into knowledge graph
        compressed = engine.compress(ctx)  # Compress context
        skills = engine.extract_skills()   # Auto-generate skills
        engine.remember(session)           # Persist session memory
        engine.share(agent_id, context)    # Share context across agents
    """

    def __init__(
        self,
        project_path: str,
        config: Optional[MemOSConfig] = None,
    ) -> None:
        self.project_path = Path(project_path).resolve()
        self.config = config or MemOSConfig(
            project_path=str(self.project_path),
            data_dir=str(self.project_path / ".memos"),
        )

        # Ensure data directory exists
        self.data_dir = Path(self.config.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Initialize subsystems lazily
        self._graph: Optional[MemGraphEngine] = None
        self._router: Optional[ContentRouter] = None
        self._extractor: Optional[SkillExtractor] = None
        self._bus: Optional[CrossAgentBus] = None

        self._sessions: dict[str, SessionContext] = {}
        self._ingested: bool = False

        logger.info(f"MemOSEngine initialized for project: {self.project_path}")

    # ── Subsystem Accessors (lazy init) ──────────────────────────────

    @property
    def graph(self) -> MemGraphEngine:
        if self._graph is None:
            self._graph = MemGraphEngine(
                db_path=str(self.data_dir / "memos_knowledge.db"),
                config=self.config,
            )
        return self._graph

    @property
    def router(self) -> ContentRouter:
        if self._router is None:
            self._router = ContentRouter(config=self.config)
        return self._router

    @property
    def extractor(self) -> SkillExtractor:
        if self._extractor is None:
            self._extractor = SkillExtractor(
                project_path=str(self.project_path),
                config=self.config,
            )
        return self._extractor

    @property
    def bus(self) -> CrossAgentBus:
        if self._bus is None:
            self._bus = CrossAgentBus(
                store_path=str(self.data_dir / "cross_agent_store.db"),
                config=self.config,
            )
        return self._bus

    # ── Core Pipeline ────────────────────────────────────────────────

    async def ingest(self) -> dict[str, Any]:
        """
        Full ingestion pipeline:
        1. Scan project files
        2. Build knowledge graph (file relationships, dependencies, git history)
        3. Extract code structure and semantics
        4. Index for fast retrieval
        """
        stats: dict[str, Any] = {
            "files_scanned": 0,
            "nodes_created": 0,
            "edges_created": 0,
            "skills_extracted": 0,
            "duration_ms": 0,
        }

        start = time.time()

        # Scan project files
        files = self._scan_project_files()
        stats["files_scanned"] = len(files)

        # Phase 1: Build knowledge graph
        graph_stats = await self.graph.build_from_project(
            project_path=str(self.project_path),
            files=files,
        )
        stats["nodes_created"] = graph_stats.get("nodes", 0)
        stats["edges_created"] = graph_stats.get("edges", 0)

        # Phase 2: Extract skills
        skills = await self.extractor.extract_all()
        stats["skills_extracted"] = len(skills)

        # Save ingestion metadata
        self._ingested = True
        self._save_ingestion_metadata(stats)

        stats["duration_ms"] = int((time.time() - start) * 1000)
        logger.info(f"Ingestion complete: {stats}")
        return stats

    async def compress(
        self,
        content: str,
        content_type: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> CompressionResult:
        """
        Compress context using the ContentRouter pipeline.
        Achieves 60-95% token reduction while preserving semantic meaning.

        Pipeline:
            ContentRouter → CacheAligner → Type-specific compressor → CCR
        """
        result = await self.router.compress(content, content_type=content_type)

        # Track savings
        if session_id and session_id in self._sessions:
            session = self._sessions[session_id]
            session.compression_savings = result.savings_ratio

        return result

    async def extract_skills(self, force: bool = False) -> list[ExtractedSkill]:
        """Extract and generate agent skills from the codebase."""
        if not self._ingested and not force:
            await self.ingest()
        return await self.extractor.extract_all()

    async def remember(
        self,
        session: SessionContext,
        tags: Optional[list[str]] = None,
    ) -> str:
        """
        Persist a session's context into the knowledge graph for cross-session recall.
        Returns the memory_id for later retrieval.
        """
        memory_id = f"mem_{session.session_id[:12]}_{int(time.time())}"

        # Create knowledge node for the session
        node = KnowledgeNode(
            id=memory_id,
            type="session_memory",
            title=f"Session {session.session_id[:8]}",
            content=json.dumps(session.get_summary(), ensure_ascii=False),
            metadata={
                "project_path": session.project_path,
                "token_count": session.token_count,
                "message_count": len(session.messages),
                "tags": tags or [],
            },
        )

        await self.graph.add_node(node)

        # Also add key messages as linked nodes
        for i, msg in enumerate(session.messages[-20:]):  # Keep last 20 messages
            if len(msg.get("content", "")) > 50:
                msg_node = KnowledgeNode(
                    id=f"{memory_id}_msg_{i}",
                    type="session_message",
                    title=f"Msg {i}: {msg['role']}",
                    content=msg["content"][:2000],  # Truncate long messages
                    metadata={"role": msg["role"]},
                )
                await self.graph.add_node(msg_node)
                await self.graph.add_edge(memory_id, msg_node.id, "contains")

        logger.info(f"Session persisted as memory: {memory_id}")
        return memory_id

    async def recall(
        self,
        query: str,
        top_k: int = 10,
        session_id: Optional[str] = None,
    ) -> list[KnowledgeNode]:
        """
        Recall relevant knowledge from past sessions and codebase.
        Solves the "context amnesia" problem by retrieving what the agent
        should know but has forgotten.
        """
        results = await self.graph.search(query, top_k=top_k)

        # Filter out current session to avoid loops
        if session_id:
            results = [
                r for r in results
                if not r.id.startswith(f"mem_{session_id[:12]}")
            ]

        return results

    async def share(
        self,
        agent_id: str,
        context: SharedContext,
        ttl_seconds: int = 3600,
    ) -> str:
        """
        Share context across agents via the CrossAgent Bus.
        Enables multi-agent workflows with shared memory.
        """
        return await self.bus.publish(agent_id, context, ttl_seconds=ttl_seconds)

    async def receive_shared(
        self,
        agent_id: str,
        topic: Optional[str] = None,
    ) -> list[SharedContext]:
        """Receive shared context from other agents."""
        return await self.bus.subscribe(agent_id, topic=topic)

    async def generate_report(self) -> dict[str, Any]:
        """Generate a comprehensive project intelligence report."""
        graph_stats = await self.graph.get_statistics()
        skills = await self.extractor.extract_all()
        bus_stats = await self.bus.get_statistics()

        return {
            "project": str(self.project_path),
            "memos_version": __import__("memos").__version__,
            "knowledge_graph": graph_stats,
            "skills": {
                "count": len(skills),
                "categories": list(set(s.category for s in skills)),
                "skills": [s.dict() for s in skills],
            },
            "cross_agent_bus": bus_stats,
            "compression_config": self.config.compression.dict(),
        }

    # ── Session Management ───────────────────────────────────────────

    def create_session(self) -> SessionContext:
        session = SessionContext(project_path=str(self.project_path))
        self._sessions[session.session_id] = session
        return session

    def get_session(self, session_id: str) -> Optional[SessionContext]:
        return self._sessions.get(session_id)

    async def close(self) -> None:
        """Clean up all subsystems."""
        if self._graph:
            await self._graph.close()
        if self._bus:
            await self._bus.close()
        logger.info("MemOSEngine shut down.")

    # ── Internal Helpers ─────────────────────────────────────────────

    def _scan_project_files(self) -> list[Path]:
        """Scan project directory for relevant files."""
        ignore_patterns = {
            ".git", "node_modules", "__pycache__", ".venv", "venv",
            ".memos", "dist", "build", ".egg-info", ".tox",
            ".pytest_cache", ".mypy_cache", ".ruff_cache",
        }
        ignore_extensions = {
            ".pyc", ".pyo", ".so", ".dll", ".dylib",
            ".jpg", ".jpeg", ".png", ".gif", ".ico", ".svg",
            ".mp4", ".mp3", ".wav", ".avi", ".mov",
            ".zip", ".tar", ".gz", ".7z", ".rar",
            ".pdf", ".doc", ".docx", ".xls", ".xlsx",
        }

        files: list[Path] = []
        for root, dirs, filenames in os.walk(self.project_path):
            # Skip ignored directories
            dirs[:] = [d for d in dirs if d not in ignore_patterns]

            for filename in filenames:
                filepath = Path(root) / filename
                if filepath.suffix.lower() in ignore_extensions:
                    continue
                if filepath.stat().st_size > 10 * 1024 * 1024:  # Skip >10MB
                    continue
                files.append(filepath)

        return files

    def _save_ingestion_metadata(self, stats: dict[str, Any]) -> None:
        """Save ingestion metadata for future incremental updates."""
        meta_path = self.data_dir / "ingestion_meta.json"
        meta = {
            "last_ingestion": time.time(),
            "project_hash": self._compute_project_hash(),
            "stats": stats,
        }
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    def _compute_project_hash(self) -> str:
        """Compute a hash of the project structure for change detection."""
        hasher = hashlib.sha256()
        for filepath in sorted(self._scan_project_files()):
            hasher.update(str(filepath.relative_to(self.project_path)).encode())
            hasher.update(str(filepath.stat().st_mtime).encode())
        return hasher.hexdigest()[:16]
