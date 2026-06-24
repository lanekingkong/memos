# MemOS Architecture Deep Dive

## System Overview

```
                    ┌───────────────────────────────┐
                    │         MemOSEngine           │
                    │   (Central Orchestrator)       │
                    └──────────┬────────────────────┘
          ┌───────────────────┼───────────────────┐
    ┌─────▼─────┐   ┌────────▼────────┐   ┌──────▼──────┐
    │ Compress   │   │   Knowledge     │   │ Cross-Agent │
    │ Subsystem  │   │   Graph         │   │ Bus         │
    └─────┬─────┘   └────────┬────────┘   └──────┬──────┘
          │                  │                    │
    ┌─────▼─────┐   ┌────────▼────────┐   ┌──────▼──────┐
    │ 6 Modes   │   │ SQLite + FTS5   │   │  Pub/Sub    │
    │ Routing   │   │ ChromaDB Vector │   │  TTL + ACL  │
    │ + CCR     │   │ NetworkX Graph  │   │  Registry   │
    └───────────┘   └─────────────────┘   └─────────────┘
```

## Component Details

### 1. MemOSEngine (`memos/core/engine.py`)

The central orchestrator. Creates and manages all subsystems with a unified lifecycle:

```
┌──────────────────────────────────────────────────────┐
│                    MemOSEngine                        │
│                                                      │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐           │
│  │ ingest() │  │ recall() │  │ share()  │           │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘           │
│       │             │             │                   │
│  ┌────▼─────┐  ┌────▼─────┐  ┌────▼─────┐           │
│  │ Knowledge│  │ Knowledge│  │CrossAgent│           │
│  │ Graph    │  │ Graph    │  │ Bus      │           │
│  └──────────┘  └──────────┘  └──────────┘           │
│                                                      │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐           │
│  │ compress │  │ extract_ │  │ generate │           │
│  │          │  │ skills() │  │_report() │           │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘           │
│       │             │             │                   │
│  ┌────▼─────┐  ┌────▼─────┐  ┌────▼─────┐           │
│  │ Content  │  │ Skill    │  │ All      │           │
│  │ Router   │  │Extractor │  │Subsystems│           │
│  └──────────┘  └──────────┘  └──────────┘           │
└──────────────────────────────────────────────────────┘
```

**Lifecycle**:
1. `__init__` — Create all subsystems lazily
2. `ingest()` — Index project files into knowledge graph
3. Operations — compress/recall/extract/share
4. `close()` — Graceful shutdown of all connections

### 2. ContentRouter (`memos/compress/router.py`)

6-mode smart compressor with content-type-aware routing:

```
Input Content → _detect_type() → Route to compressor
                                      │
         ┌────────────────────────────┼────────────────────────────┐
         │              │             │             │              │
    JSON Minify    Code Strip    Log Dedup    Shell Clean    Markdown    Text Compress
         │              │             │             │              │            │
         └──────────────┴─────────────┴─────────────┴──────────────┴────────────┘
                                      │
                              CCR Wrapper (optional)
                                      │
                              Cache Aligner
                                      │
                              CompressionResult
```

**CCR (Cache-Compress-Retrieve)** format enables reversible compression:
```
[CCR:hash] Original ({n} chars) available via headroom_retrieve('hash')
```

### 3. MemGraphEngine (`memos/graph/knowledge.py`)

Triple-store knowledge graph with hybrid search:

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Structured Graph | SQLite + FTS5 | Nodes, edges, full-text search |
| Semantic Index | ChromaDB | Vector similarity search |
| Graph Analysis | NetworkX | Traversal, PageRank, centrality |

**Node Types**: file, function, class, session, concept, decision

**Search Pipeline**:
1. Exact ID lookup
2. FTS5 full-text keyword search
3. ChromaDB semantic similarity
4. NetworkX graph traversal (neighbors, related nodes)
5. Combined ranking

### 4. SkillExtractor (`memos/skills/extractor.py`)

Reverse-engineers codebases into AI agent skills:

```
Codebase → Parse → Extract Patterns → Generate SKILL.md
     │                    │
     │          ┌─────────┼─────────┐
     │    Source Files  Tests    Documentation
     │          │         │           │
     ▼          ▼         ▼           ▼
   AST Parse → identify functions → categorize by:
              • Purpose (auth, data, ui, etc.)
              • Complexity
              • Dependencies
              • Test coverage
                         │
                    SKILL.md
```

**Export Formats**: Claude Code (SKILL.md), Cursor (.cursorrules), Gemini CLI

### 5. CrossAgentBus (`memos/bus/shared.py`)

Pub/sub message bus with agent registry:

```
Agent A (Claude)          Agent B (Codex)          Agent C (Cursor)
     │                         │                         │
     ├─ publish(topic) ──►  ┌──▼──────────────────┐     │
     │                      │   CrossAgentBus      │     │
     ├─ subscribe(topic)◄──│                      │     │
     │                      │  ┌────────────────┐  │     │
     │                      │  │ Agent Registry  │  │◄─── subscribe
     │                      │  │ (capabilities)  │  │     │
     │                      │  └────────────────┘  │     │
     │                      │  ┌────────────────┐  │     │
     │                      │  │   TTL Manager   │  │     │
     │                      │  └────────────────┘  │     │
     │                      └──────────────────────┘     │
```

### 6. MCP Server (`memos/mcp/server.py`)

Model Context Protocol server exposing 7 tools:

- `memos_remember` — Persist session context
- `memos_recall` — Query knowledge graph
- `memos_compress` — Compress context (60-95%)
- `memos_extract_skills` — Auto-generate agent skills
- `memos_share` — Share context via bus
- `memos_receive` — Receive shared context
- `memos_report` — Project intelligence report

## Data Flow: Session Lifecycle

```
1. Agent starts session
        │
2. memos_remember("Working on auth module")
        │
        ▼
3. Knowledge Graph stores:
   - Session node → linked to files touched
   - Concepts extracted from conversation
   - Decision nodes created
        │
4. Next session: memos_recall("auth")
        │
        ▼
5. Returns: files, past decisions, related concepts
        │
6. Agent has full context without re-explanation
```
