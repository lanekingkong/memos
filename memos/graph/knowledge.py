"""
MemGraph - Persistent Knowledge Graph for Cross-Session Agent Memory.

Solves the "context amnesia" problem by maintaining a persistent,
queryable knowledge graph of everything the agent has learned about
the project across all sessions.

Architecture:
    - SQLite-based graph storage for portability
    - ChromaDB vector embeddings for semantic search
    - NetworkX for graph traversal and relationship analysis
    - Automatic pruning of stale nodes

Inspired by:
    - headroom's cross-agent memory store
    - Understand-Anything / CodeGraph (code knowledge graphs)
    - LangChain's context engineering research
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import networkx as nx

from memos.config import MemOSConfig, KnowledgeGraphConfig

# Try importing ChromaDB for semantic search (optional)
try:
    import chromadb
    HAS_CHROMA = True
except ImportError:
    HAS_CHROMA = False


@dataclass
class KnowledgeNode:
    """A node in the knowledge graph representing a piece of knowledge."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: str = "generic"               # file, function, class, session_memory, etc.
    title: str = ""
    content: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    importance: float = 1.0             # 0.0-1.0 importance score


@dataclass
class KnowledgeEdge:
    """An edge in the knowledge graph representing a relationship."""

    source: str
    target: str
    type: str = "related"               # contains, imports, depends_on, calls, etc.
    weight: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)


class MemGraphEngine:
    """
    Persistent knowledge graph engine for AI agent memory.

    Combines:
        1. SQLite for structured graph storage and fast traversal
        2. ChromaDB (optional) for semantic vector search
        3. NetworkX for in-memory graph algorithms

    Usage:
        graph = MemGraphEngine(db_path="./.memos/knowledge.db")
        await graph.build_from_project(project_path, files)
        results = await graph.search("database connection error handling")
        await graph.remember_session(session_id, summary)
    """

    def __init__(
        self,
        db_path: str,
        config: MemOSConfig,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.kg_config = config.knowledge_graph

        # SQLite connection
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

        # In-memory graph for fast traversal
        self._graph = nx.DiGraph()

        # ChromaDB for semantic search (optional)
        self._chroma: Any = None
        if HAS_CHROMA:
            try:
                chroma_path = str(self.db_path.parent / "chroma_embeddings")
                self._chroma = chromadb.PersistentClient(path=chroma_path)
                self._collection = self._chroma.get_or_create_collection(
                    name="memos_knowledge",
                    metadata={"hnsw:space": "cosine"},
                )
            except Exception:
                self._chroma = None

    def _init_db(self) -> None:
        """Initialize SQLite schema."""
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS nodes (
                id TEXT PRIMARY KEY,
                type TEXT NOT NULL DEFAULT 'generic',
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                last_accessed REAL NOT NULL,
                importance REAL NOT NULL DEFAULT 1.0
            );

            CREATE TABLE IF NOT EXISTS edges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'related',
                weight REAL NOT NULL DEFAULT 1.0,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                FOREIGN KEY(source) REFERENCES nodes(id) ON DELETE CASCADE,
                FOREIGN KEY(target) REFERENCES nodes(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
            CREATE INDEX IF NOT EXISTS idx_nodes_created ON nodes(created_at);
            CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source);
            CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target);
            CREATE INDEX IF NOT EXISTS idx_edges_type ON edges(type);

            -- Full-text search
            CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
                title, content, content=nodes, content_rowid=rowid
            );

            -- Triggers to keep FTS in sync
            CREATE TRIGGER IF NOT EXISTS nodes_ai AFTER INSERT ON nodes BEGIN
                INSERT INTO nodes_fts(rowid, title, content)
                VALUES (new.rowid, new.title, new.content);
            END;

            CREATE TRIGGER IF NOT EXISTS nodes_ad AFTER DELETE ON nodes BEGIN
                INSERT INTO nodes_fts(nodes_fts, rowid, title, content)
                VALUES ('delete', old.rowid, old.title, old.content);
            END;

            CREATE TRIGGER IF NOT EXISTS nodes_au AFTER UPDATE ON nodes BEGIN
                INSERT INTO nodes_fts(nodes_fts, rowid, title, content)
                VALUES ('delete', old.rowid, old.title, old.content);
                INSERT INTO nodes_fts(rowid, title, content)
                VALUES (new.rowid, new.title, new.content);
            END;
        """)
        self._conn.commit()

    # ── Build Knowledge Graph ────────────────────────────────────────

    async def build_from_project(
        self,
        project_path: str,
        files: list[Path],
    ) -> dict[str, int]:
        """
        Build knowledge graph from project files.
        Extracts: file nodes, import edges, function/class nodes, dependency edges.
        """
        stats = {"nodes": 0, "edges": 0}

        project_root = Path(project_path)

        # Phase 1: Create file nodes
        file_nodes: dict[str, str] = {}
        for filepath in files:
            try:
                rel_path = str(filepath.relative_to(project_root))
                content = filepath.read_text(encoding="utf-8", errors="replace")

                node = KnowledgeNode(
                    id=f"file:{rel_path}",
                    type="file",
                    title=rel_path,
                    content=content[:10000],  # Truncate
                    metadata={
                        "path": str(filepath),
                        "relative_path": rel_path,
                        "extension": filepath.suffix,
                        "size_bytes": filepath.stat().st_size,
                        "modified": filepath.stat().st_mtime,
                    },
                )
                await self.add_node(node)
                file_nodes[rel_path] = node.id
                stats["nodes"] += 1

                # Extract imports (Python)
                if filepath.suffix == ".py":
                    edges = self._extract_python_imports(
                        rel_path, content, file_nodes, project_root
                    )
                    for edge in edges:
                        await self.add_edge(edge.source, edge.target, edge.type)
                        stats["edges"] += 1

                # Extract imports (JavaScript/TypeScript)
                elif filepath.suffix in (".js", ".ts", ".jsx", ".tsx"):
                    edges = self._extract_js_imports(
                        rel_path, content, file_nodes, project_root
                    )
                    for edge in edges:
                        await self.add_edge(edge.source, edge.target, edge.type)
                        stats["edges"] += 1

                # Extract function/class definitions
                def_edges = self._extract_definitions(
                    rel_path, content, filepath.suffix
                )
                for edge in def_edges:
                    await self.add_edge(edge.source, edge.target, edge.type)
                    stats["edges"] += 1

            except (OSError, UnicodeDecodeError):
                continue

        # Phase 2: Link related files by directory proximity
        dir_groups: dict[str, list[str]] = {}
        for rel_path in file_nodes:
            dir_path = str(Path(rel_path).parent)
            dir_groups.setdefault(dir_path, []).append(rel_path)

        for dir_path, file_list in dir_groups.items():
            for i in range(len(file_list)):
                for j in range(i + 1, min(i + 5, len(file_list))):
                    await self.add_edge(
                        file_nodes[file_list[i]],
                        file_nodes[file_list[j]],
                        "same_directory",
                    )
                    stats["edges"] += 1

        # Phase 3: Build directory hierarchy
        for rel_path in file_nodes:
            parent = str(Path(rel_path).parent)
            if parent and parent != ".":
                parent_id = f"dir:{parent}"
                if parent_id not in {n.id for n in [KnowledgeNode()]}:
                    # Try to add directory node
                    dir_node = KnowledgeNode(
                        id=parent_id,
                        type="directory",
                        title=parent,
                        content="",
                    )
                    try:
                        await self.add_node(dir_node)
                    except Exception:
                        pass
                try:
                    await self.add_edge(parent_id, file_nodes[rel_path], "contains")
                except Exception:
                    pass

        return stats

    # ── Node & Edge Operations ───────────────────────────────────────

    async def add_node(self, node: KnowledgeNode) -> None:
        """Add or update a knowledge node."""
        cursor = self._conn.execute(
            """INSERT OR REPLACE INTO nodes
               (id, type, title, content, metadata_json, created_at, last_accessed, importance)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                node.id, node.type, node.title, node.content,
                json.dumps(node.metadata, ensure_ascii=False),
                node.created_at, node.last_accessed, node.importance,
            ),
        )
        self._conn.commit()

        # Update in-memory graph
        self._graph.add_node(
            node.id,
            type=node.type,
            title=node.title,
            importance=node.importance,
        )

    async def add_edge(
        self,
        source: str,
        target: str,
        edge_type: str = "related",
        weight: float = 1.0,
    ) -> None:
        """Add an edge between two nodes."""
        try:
            self._conn.execute(
                """INSERT INTO edges (source, target, type, weight)
                   VALUES (?, ?, ?, ?)""",
                (source, target, edge_type, weight),
            )
            self._conn.commit()

            self._graph.add_edge(source, target, type=edge_type, weight=weight)
        except sqlite3.IntegrityError:
            pass  # Edge already exists or nodes don't exist

    async def get_node(self, node_id: str) -> Optional[KnowledgeNode]:
        """Retrieve a node by ID."""
        row = self._conn.execute(
            "SELECT * FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()

        if row is None:
            return None

        # Update last_accessed
        self._conn.execute(
            "UPDATE nodes SET last_accessed = ? WHERE id = ?",
            (time.time(), node_id),
        )
        self._conn.commit()

        return KnowledgeNode(
            id=row["id"],
            type=row["type"],
            title=row["title"],
            content=row["content"],
            metadata=json.loads(row["metadata_json"]),
            created_at=row["created_at"],
            last_accessed=row["last_accessed"],
            importance=row["importance"],
        )

    async def get_neighbors(
        self,
        node_id: str,
        edge_type: Optional[str] = None,
        max_depth: int = 2,
    ) -> list[KnowledgeNode]:
        """Get neighbor nodes up to max_depth hops away."""
        if node_id not in self._graph:
            return []

        visited: set[str] = {node_id}
        frontier = {node_id}
        results: list[KnowledgeNode] = []

        for _ in range(max_depth):
            next_frontier: set[str] = set()
            for nid in frontier:
                for neighbor in self._graph.neighbors(nid):
                    if neighbor not in visited:
                        visited.add(neighbor)
                        next_frontier.add(neighbor)
                        node = await self.get_node(neighbor)
                        if node:
                            results.append(node)

            # Also traverse incoming edges
            for nid in frontier:
                for pred in self._graph.predecessors(nid):
                    if pred not in visited:
                        visited.add(pred)
                        next_frontier.add(pred)
                        node = await self.get_node(pred)
                        if node:
                            results.append(node)

            frontier = next_frontier

        return results

    # ── Search ───────────────────────────────────────────────────────

    async def search(
        self,
        query: str,
        top_k: int = 10,
        node_type: Optional[str] = None,
    ) -> list[KnowledgeNode]:
        """
        Search knowledge graph using combined FTS + graph traversal.
        """
        results: list[KnowledgeNode] = []
        seen_ids: set[str] = set()

        # 1. Full-text search
        fts_query = query.replace("'", "''")
        type_filter = f"AND n.type = '{node_type}'" if node_type else ""

        rows = self._conn.execute(
            f"""SELECT n.* FROM nodes n
                INNER JOIN nodes_fts fts ON n.rowid = fts.rowid
                WHERE nodes_fts MATCH ? {type_filter}
                ORDER BY rank
                LIMIT ?""",
            (fts_query, top_k * 2),
        ).fetchall()

        for row in rows:
            if row["id"] not in seen_ids:
                seen_ids.add(row["id"])
                results.append(KnowledgeNode(
                    id=row["id"],
                    type=row["type"],
                    title=row["title"],
                    content=row["content"],
                    metadata=json.loads(row["metadata_json"]),
                    created_at=row["created_at"],
                    last_accessed=row["last_accessed"],
                    importance=row["importance"],
                ))

        # 2. Vector search (ChromaDB) if available
        if self._chroma and len(results) < top_k:
            try:
                chroma_results = self._collection.query(
                    query_texts=[query],
                    n_results=top_k - len(results),
                )
                for doc_id in chroma_results.get("ids", [[]])[0]:
                    if doc_id not in seen_ids:
                        node = await self.get_node(doc_id)
                        if node:
                            seen_ids.add(doc_id)
                            results.append(node)
            except Exception:
                pass

        # 3. Rank by graph importance (PageRank-like)
        if results:
            results.sort(key=lambda n: n.importance, reverse=True)

        return results[:top_k]

    async def search_by_pattern(
        self,
        pattern: str,
        node_type: str = "file",
    ) -> list[KnowledgeNode]:
        """Search by file path pattern (glob-like)."""
        import fnmatch

        rows = self._conn.execute(
            "SELECT * FROM nodes WHERE type = ?", (node_type,)
        ).fetchall()

        results: list[KnowledgeNode] = []
        for row in rows:
            if fnmatch.fnmatch(row["title"], pattern):
                results.append(KnowledgeNode(
                    id=row["id"],
                    type=row["type"],
                    title=row["title"],
                    content=row["content"],
                    metadata=json.loads(row["metadata_json"]),
                    created_at=row["created_at"],
                    last_accessed=row["last_accessed"],
                    importance=row["importance"],
                ))

        return results

    # ── Statistics & Maintenance ─────────────────────────────────────

    async def get_statistics(self) -> dict[str, Any]:
        """Get graph statistics."""
        node_count = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM nodes"
        ).fetchone()["cnt"]

        edge_count = self._conn.execute(
            "SELECT COUNT(*) as cnt FROM edges"
        ).fetchone()["cnt"]

        type_dist = {}
        rows = self._conn.execute(
            "SELECT type, COUNT(*) as cnt FROM nodes GROUP BY type"
        ).fetchall()
        for row in rows:
            type_dist[row["type"]] = row["cnt"]

        edge_type_dist = {}
        rows = self._conn.execute(
            "SELECT type, COUNT(*) as cnt FROM edges GROUP BY type"
        ).fetchall()
        for row in rows:
            edge_type_dist[row["type"]] = row["cnt"]

        return {
            "total_nodes": node_count,
            "total_edges": edge_count,
            "node_types": type_dist,
            "edge_types": edge_type_dist,
            "db_size_bytes": self.db_path.stat().st_size if self.db_path.exists() else 0,
        }

    async def prune_stale(self, ttl_days: int = 90) -> int:
        """Remove nodes older than ttl_days."""
        cutoff = time.time() - (ttl_days * 86400)
        cursor = self._conn.execute(
            "DELETE FROM nodes WHERE last_accessed < ? AND type != 'file'",
            (cutoff,),
        )
        self._conn.commit()
        pruned = cursor.rowcount

        # Rebuild in-memory graph
        self._rebuild_in_memory()

        return pruned

    async def close(self) -> None:
        """Close database connections and release resources."""
        if self._chroma is not None:
            try:
                self._chroma.reset()
                del self._chroma
            except Exception:
                pass
            self._chroma = None
            self._collection = None
        self._conn.close()

    # ── Internal Helpers ─────────────────────────────────────────────

    def _extract_python_imports(
        self,
        rel_path: str,
        content: str,
        file_nodes: dict[str, str],
        project_root: Path,
    ) -> list[KnowledgeEdge]:
        """Extract Python import relationships."""
        import re

        edges: list[KnowledgeEdge] = []
        source_id = f"file:{rel_path}"

        # Match: from X import Y, import X
        patterns = [
            r"^(?:from\s+(\S+)\s+import|import\s+(\S+))",
        ]

        for line in content.split("\n"):
            for pattern in patterns:
                match = re.match(pattern, line.strip())
                if match:
                    module = match.group(1) or match.group(2)
                    if not module:
                        continue
                    # Convert module path to file path
                    module_path = module.replace(".", "/") + ".py"
                    if module_path in file_nodes:
                        edges.append(KnowledgeEdge(
                            source=source_id,
                            target=file_nodes[module_path],
                            type="imports",
                        ))
                    # Also try as __init__.py
                    init_path = module.replace(".", "/") + "/__init__.py"
                    if init_path in file_nodes:
                        edges.append(KnowledgeEdge(
                            source=source_id,
                            target=file_nodes[init_path],
                            type="imports",
                        ))

        return edges

    def _extract_js_imports(
        self,
        rel_path: str,
        content: str,
        file_nodes: dict[str, str],
        project_root: Path,
    ) -> list[KnowledgeEdge]:
        """Extract JavaScript/TypeScript import relationships."""
        import re

        edges: list[KnowledgeEdge] = []
        source_id = f"file:{rel_path}"

        # Match: import X from './Y', require('./Y')
        patterns = [
            r"""from\s+['"](\.\.?/[^'"]+)['"]""",
            r"""import\s+['"](\.\.?/[^'"]+)['"]""",
            r"""require\s*\(\s*['"](\.\.?/[^'"]+)['"]""",
        ]

        for line in content.split("\n"):
            for pattern in patterns:
                match = re.search(pattern, line)
                if match:
                    import_path = match.group(1)
                    # Resolve relative path
                    resolved = str(
                        (Path(rel_path).parent / import_path).resolve()
                    )
                    # Try with extensions
                    for ext in ("", ".js", ".ts", ".jsx", ".tsx", "/index.js", "/index.ts"):
                        candidate = resolved + ext
                        if candidate in file_nodes:
                            edges.append(KnowledgeEdge(
                                source=source_id,
                                target=file_nodes[candidate],
                                type="imports",
                            ))
                            break

        return edges

    def _extract_definitions(
        self,
        rel_path: str,
        content: str,
        extension: str,
    ) -> list[KnowledgeEdge]:
        """Extract function/class definitions and link to file node."""
        import re

        edges: list[KnowledgeEdge] = []
        source_id = f"file:{rel_path}"

        if extension == ".py":
            # Match: def function_name, class ClassName
            for match in re.finditer(
                r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)",
                content,
                re.MULTILINE,
            ):
                name = match.group(1)
                def_node = KnowledgeNode(
                    id=f"def:{rel_path}:{name}",
                    type="class" if "class" in match.group(0) else "function",
                    title=name,
                    content=match.group(0),
                    metadata={"file": rel_path, "line": content[:match.start()].count("\n") + 1},
                )
                # We just create the edge, not the node (done during add_node)
                edges.append(KnowledgeEdge(
                    source=source_id,
                    target=def_node.id,
                    type="defines",
                ))

        elif extension in (".js", ".ts", ".jsx", ".tsx"):
            for match in re.finditer(
                r"(?:export\s+)?(?:async\s+)?(?:function|class)\s+(\w+)",
                content,
                re.MULTILINE,
            ):
                name = match.group(1)
                def_node = KnowledgeNode(
                    id=f"def:{rel_path}:{name}",
                    type="class" if "class" in match.group(0) else "function",
                    title=name,
                    content="",
                    metadata={"file": rel_path},
                )
                edges.append(KnowledgeEdge(
                    source=source_id,
                    target=def_node.id,
                    type="defines",
                ))

        return edges

    def _rebuild_in_memory(self) -> None:
        """Rebuild the in-memory NetworkX graph from SQLite."""
        self._graph = nx.DiGraph()

        rows = self._conn.execute("SELECT id, type, title, importance FROM nodes").fetchall()
        for row in rows:
            self._graph.add_node(
                row["id"],
                type=row["type"],
                title=row["title"],
                importance=row["importance"],
            )

        rows = self._conn.execute(
            "SELECT source, target, type, weight FROM edges"
        ).fetchall()
        for row in rows:
            self._graph.add_edge(
                row["source"], row["target"],
                type=row["type"],
                weight=row["weight"],
            )
