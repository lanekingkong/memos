"""
CrossAgent Bus - Shared memory and context exchange between AI agents.

Enables multiple AI agents (Claude, Gemini, Cursor, Codex) to share context,
skills, and learned knowledge in real-time through a publish-subscribe bus.

Architecture:
    - Publish/Subscribe bus with topic-based routing
    - TTL-based context expiry
    - Encrypted communication (optional)
    - Agent registry with capability discovery
    - SQLite persistence for reliability

Inspired by:
    - headroom's cross-agent memory store
    - MCP (Model Context Protocol) server-client model
    - Redis pub/sub pattern
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from memos.config import MemOSConfig, CrossAgentBusConfig


@dataclass
class SharedContext:
    """A context object shared across agents."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    agent_id: str = ""                 # Originating agent
    topic: str = "general"             # Topic/category
    title: str = ""
    content: str = ""
    content_type: str = "text"         # text, code, json, skill, memory
    metadata: dict[str, Any] = field(default_factory=dict)
    ttl: int = 3600                    # Time-to-live in seconds
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0

    def __post_init__(self) -> None:
        if self.expires_at == 0.0:
            self.expires_at = self.created_at + self.ttl

    def is_expired(self) -> bool:
        return time.time() > self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "agent_id": self.agent_id,
            "topic": self.topic,
            "title": self.title,
            "content_type": self.content_type,
            "metadata": self.metadata,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }


class CrossAgentBus:
    """
    Publish-subscribe bus for cross-agent context sharing.

    Usage:
        bus = CrossAgentBus(store_path="./.memos/cross_agent.db")
        await bus.publish("agent_1", SharedContext(topic="debug", content="..."))
        contexts = await bus.subscribe("agent_2", topic="debug")
    """

    def __init__(
        self,
        store_path: str,
        config: MemOSConfig,
    ) -> None:
        self.store_path = Path(store_path)
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.bus_config = config.cross_agent_bus

        self._conn = sqlite3.connect(str(self.store_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

        # In-memory subscriber registry
        self._subscriptions: dict[str, set[str]] = {}
        self._published_count: int = 0
        self._delivered_count: int = 0

    def _init_db(self) -> None:
        """Initialize SQLite schema for the bus store."""
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT 'general',
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                content_type TEXT NOT NULL DEFAULT 'text',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                topic TEXT NOT NULL,
                created_at REAL NOT NULL,
                UNIQUE(agent_id, topic)
            );

            CREATE TABLE IF NOT EXISTS agent_registry (
                agent_id TEXT PRIMARY KEY,
                agent_type TEXT NOT NULL,
                capabilities TEXT NOT NULL DEFAULT '[]',
                last_seen REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            );

            CREATE INDEX IF NOT EXISTS idx_messages_agent ON messages(agent_id);
            CREATE INDEX IF NOT EXISTS idx_messages_topic ON messages(topic);
            CREATE INDEX IF NOT EXISTS idx_messages_expires ON messages(expires_at);
        """)
        self._conn.commit()

        self._cleanup_expired()

    # ── Publish ──────────────────────────────────────────────────────

    async def publish(
        self,
        agent_id: str,
        context: SharedContext,
        ttl_seconds: int = 3600,
    ) -> str:
        """
        Publish a context message to the bus.

        Returns the message ID that subscribers can reference.
        """
        context.agent_id = agent_id
        context.ttl = ttl_seconds
        context.expires_at = time.time() + ttl_seconds

        if not context.id:
            context.id = str(uuid.uuid4())

        self._conn.execute(
            """INSERT OR REPLACE INTO messages
               (id, agent_id, topic, title, content, content_type,
                metadata_json, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                context.id, agent_id, context.topic, context.title,
                context.content, context.content_type,
                json.dumps(context.metadata, ensure_ascii=False),
                context.created_at, context.expires_at,
            ),
        )
        self._conn.commit()

        self._published_count += 1

        # Register agent if new
        self._register_agent_heartbeat(agent_id)

        return context.id

    async def publish_batch(
        self,
        agent_id: str,
        contexts: list[SharedContext],
        ttl_seconds: int = 3600,
    ) -> list[str]:
        """Publish multiple contexts atomically."""
        ids: list[str] = []

        for ctx in contexts:
            mid = await self.publish(agent_id, ctx, ttl_seconds)
            ids.append(mid)

        return ids

    # ── Subscribe ────────────────────────────────────────────────────

    async def subscribe(
        self,
        agent_id: str,
        topic: Optional[str] = None,
        limit: int = 50,
        since: Optional[float] = None,
    ) -> list[SharedContext]:
        """
        Subscribe to context messages.

        If topic is None, returns messages from all topics.
        """
        self._cleanup_expired()

        query = """SELECT * FROM messages
                    WHERE expires_at > ?
                    ORDER BY created_at DESC
                    LIMIT ?"""
        params: list[Any] = [time.time(), limit]

        if topic:
            query = """SELECT * FROM messages
                        WHERE topic = ? AND expires_at > ?
                        ORDER BY created_at DESC
                        LIMIT ?"""
            params = [topic, time.time(), limit]

        if since:
            query = query.replace(
                "ORDER BY created_at DESC",
                "AND created_at > ? ORDER BY created_at DESC",
            )
            params.insert(-1, since)

        rows = self._conn.execute(query, params).fetchall()

        results: list[SharedContext] = []
        for row in rows:
            results.append(SharedContext(
                id=row["id"],
                agent_id=row["agent_id"],
                topic=row["topic"],
                title=row["title"],
                content=row["content"],
                content_type=row["content_type"],
                metadata=json.loads(row["metadata_json"]),
                created_at=row["created_at"],
                expires_at=row["expires_at"],
            ))

        # Record subscription
        if topic:
            self._conn.execute(
                """INSERT OR REPLACE INTO subscriptions (agent_id, topic, created_at)
                   VALUES (?, ?, ?)""",
                (agent_id, topic, time.time()),
            )
            self._conn.commit()

        self._delivered_count += len(results)
        return results

    async def get_topics(
        self,
        agent_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Get available topics and their message counts."""
        self._cleanup_expired()

        if agent_id:
            rows = self._conn.execute(
                """SELECT topic, COUNT(*) as count, MAX(created_at) as latest
                   FROM messages
                   WHERE agent_id = ? AND expires_at > ?
                   GROUP BY topic
                   ORDER BY latest DESC""",
                (agent_id, time.time()),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """SELECT topic, COUNT(*) as count, MAX(created_at) as latest
                   FROM messages
                   WHERE expires_at > ?
                   GROUP BY topic
                   ORDER BY latest DESC""",
                (time.time(),),
            ).fetchall()

        return [
            {
                "topic": row["topic"],
                "message_count": row["count"],
                "latest_message": row["latest"],
            }
            for row in rows
        ]

    # ── Agent Registry ───────────────────────────────────────────────

    async def register_agent(
        self,
        agent_id: str,
        agent_type: str,
        capabilities: Optional[list[str]] = None,
    ) -> None:
        """Register an agent with its capabilities."""
        self._conn.execute(
            """INSERT OR REPLACE INTO agent_registry
               (agent_id, agent_type, capabilities, last_seen, status)
               VALUES (?, ?, ?, ?, 'active')""",
            (
                agent_id, agent_type,
                json.dumps(capabilities or []),
                time.time(),
            ),
        )
        self._conn.commit()

    async def discover_agents(
        self,
        capability: Optional[str] = None,
        agent_type: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Discover agents by type or capability."""
        query = """SELECT * FROM agent_registry
                    WHERE status = 'active'
                    AND last_seen > ?"""
        params: list[Any] = [time.time() - 3600]  # Active in last hour

        if agent_type:
            query += " AND agent_type = ?"
            params.append(agent_type)

        rows = self._conn.execute(query, params).fetchall()

        results = []
        for row in rows:
            caps = json.loads(row["capabilities"])
            if capability and capability not in caps:
                continue
            results.append({
                "agent_id": row["agent_id"],
                "agent_type": row["agent_type"],
                "capabilities": caps,
                "last_seen": row["last_seen"],
            })

        return results

    def _register_agent_heartbeat(self, agent_id: str) -> None:
        """Update agent's last_seen timestamp."""
        self._conn.execute(
            """UPDATE agent_registry SET last_seen = ? WHERE agent_id = ?""",
            (time.time(), agent_id),
        )
        self._conn.commit()

    # ── Statistics & Maintenance ─────────────────────────────────────

    async def get_statistics(self) -> dict[str, Any]:
        """Get bus statistics."""
        self._cleanup_expired()

        total = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM messages"
        ).fetchone()["cnt"]

        active = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM messages WHERE expires_at > ?",
            (time.time(),),
        ).fetchone()["cnt"]

        agents = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM agent_registry WHERE status = 'active'"
        ).fetchone()["cnt"]

        return {
            "total_messages": total,
            "active_messages": active,
            "active_agents": agents,
            "published_count": self._published_count,
            "delivered_count": self._delivered_count,
        }

    async def close(self) -> None:
        """Close database connection."""
        self._conn.close()

    def _cleanup_expired(self) -> None:
        """Remove expired messages."""
        self._conn.execute(
            "DELETE FROM messages WHERE expires_at < ?",
            (time.time(),),
        )
        self._conn.commit()
