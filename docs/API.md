# MemOS API Reference

## Core Classes

### MemOSEngine

The central orchestrator that wires all subsystems together.

```python
from memos import MemOSEngine, MemOSConfig

config = MemOSConfig(project_path="/path/to/project")
engine = MemOSEngine(project_path="/path/to/project", config=config)
```

#### Methods

| Method | Signature | Returns | Description |
|--------|-----------|---------|-------------|
| `ingest` | `async ingest() -> dict` | `dict` with stats | Index all project files into knowledge graph |
| `compress` | `async compress(content: str, content_type: str = None) -> CompressionResult` | `CompressionResult` | Compress content with content-type-aware routing |
| `extract_skills` | `async extract_skills() -> list[ExtractedSkill]` | `list[ExtractedSkill]` | Auto-extract AI agent skills from codebase |
| `remember` | `async remember(session: SessionContext, tags: list = None) -> str` | `str` memory_id | Persist session context to knowledge graph |
| `recall` | `async recall(query: str, top_k: int = 10) -> list[KnowledgeNode]` | `list[KnowledgeNode]` | Query knowledge graph for relevant context |
| `share` | `async share(agent_id: str, context: SharedContext) -> str` | `str` message_id | Share context via cross-agent bus |
| `receive_shared` | `async receive_shared(agent_id: str, topic: str = None) -> list[SharedContext]` | `list[SharedContext]` | Receive shared context from bus |
| `generate_report` | `async generate_report() -> dict` | `dict` | Generate comprehensive project intelligence report |
| `create_session` | `create_session() -> SessionContext` | `SessionContext` | Create a new session for tracking context |
| `close` | `async close()` | None | Close all connections |

### MemOSConfig

Configuration for all MemOS subsystems.

```python
from memos.config import MemOSConfig, CompressionConfig, KnowledgeGraphConfig, SkillExtractionConfig, CrossAgentBusConfig

config = MemOSConfig(
    project_path="/path/to/project",
    data_dir="/path/to/project/.memos",
    log_level="INFO",
    
    # Compression settings
    compression=CompressionConfig(
        target_savings_ratio=0.70,
        min_content_length=100,
        max_content_length=1_000_000,
        cache_enabled=True,
        ccr_enabled=True,
    ),
    
    # Knowledge graph settings
    knowledge_graph=KnowledgeGraphConfig(
        max_nodes=100_000,
        max_edges=1_000_000,
        vector_dimension=768,
        similarity_threshold=0.7,
    ),
    
    # Skill extraction settings
    skill_extraction=SkillExtractionConfig(
        skill_format="claude",
        extract_tests=True,
        extract_docs=True,
        output_dir=".claude/skills",
    ),
    
    # Cross-agent bus settings
    cross_agent_bus=CrossAgentBusConfig(
        enabled=True,
        max_message_size=1_000_000,
        default_ttl=3600,
        pub_sub_max_subscribers=100,
    ),
)
```

### CompressionResult

```python
@dataclass
class CompressionResult:
    original: str           # Original content
    compressed: str         # Compressed content
    original_tokens: int    # Token count before
    compressed_tokens: int  # Token count after
    savings_percent: float  # Percentage saved
    savings_ratio: float    # Ratio (0.0-1.0)
    content_type: str       # Detected content type
    algorithm: str          # Algorithm used
```

### SessionContext

```python
session = engine.create_session()
session.add_message("user", "Fix the authentication bug")
session.add_tool_output("read_file", "File contents...")
session.files_read = ["src/auth.py", "src/models.py"]
session.files_modified = ["src/auth.py"]

summary = session.get_summary()
# {
#     "project_path": "/path/to/project",
#     "message_count": 1,
#     "tool_output_count": 1,
#     "files_read": [...],
#     "files_modified": [...],
#     "token_count": 150,
# }

session.to_dict()  # Serializable dict
```

### ContentRouter

```python
from memos.compress.router import ContentRouter, ContentType

router = ContentRouter(config)

# Auto-detect type and compress
result = await router.compress(large_text)

# Force specific type
result = await router.compress(json_str, content_type="json")

# Get compression stats
stats = await router.get_statistics()
# {
#     "total_compressed": 42,
#     "total_tokens_saved": 150000,
#     "avg_savings_percent": 68.5,
# }
```

Supported content types: `json`, `code`, `text`, `log`, `markdown`, `shell_output`.

### MemGraphEngine

```python
from memos.graph.knowledge import MemGraphEngine, KnowledgeNode

graph = MemGraphEngine(db_path=".memos/knowledge.db", config=config)

# Build from project
stats = await graph.build_from_project(project_path, files)

# Search
results = await graph.search("database connection", top_k=10)
for node in results:
    print(f"[{node.type}] {node.title}: {node.content[:200]}")

# Get neighbors
neighbors = await graph.get_neighbors("file:src/auth.py", max_depth=2)

# Get statistics
stats = await graph.get_statistics()
# {"total_nodes": 523, "total_edges": 1247, ...}

await graph.close()
```

### SkillExtractor

```python
from memos.skills.extractor import SkillExtractor

extractor = SkillExtractor(project_path="/path/to/project", config=config)

# Extract all skills
skills = await extractor.extract_all()
for skill in skills:
    print(f"{skill.name} ({skill.category}): {skill.confidence:.0%}")

# Export to Claude Code format
exported = await extractor.export_skills(skills, output_dir=".claude/skills", format="claude")

# Single skill as SKILL.md
print(skills[0].to_skill_md())
```

### CrossAgentBus

```python
from memos.bus.shared import CrossAgentBus, SharedContext

bus = CrossAgentBus(store_path=".memos/cross_agent.db", config=config)

# Register agent
await bus.register_agent("claude_1", "claude", ["python", "code-review"])

# Publish
ctx = SharedContext(
    agent_id="claude_1",
    topic="deployment",
    title="Deploy Notes",
    content="Deployed v1.2.3 to staging",
)
await bus.publish("claude_1", ctx)

# Subscribe
messages = await bus.subscribe("agent_2", topic="deployment")

# Discover agents
py_agents = await bus.discover_agents(capability="python")

await bus.close()
```

### MemOSMCPServer

```python
from memos.mcp.server import MemOSMCPServer

server = MemOSMCPServer()

# Handle MCP JSON-RPC request
response = await server.handle_request({
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {
        "name": "memos_recall",
        "arguments": {
            "query": "authentication flow",
            "project_path": "/path/to/project"
        }
    }
})

# Run as stdio server
await MemOSMCPServer.run_stdio()
```

## CLI Reference

```bash
# Index project
memos ingest /path/to/project

# Compress content
memos compress "$(cat large_file.txt)" --type code

# Extract skills
memos extract-skills /path/to/project --output-dir .claude/skills --format claude

# Recall knowledge
memos recall "how does auth work" /path/to/project --top-k 5

# Generate report
memos report /path/to/project --output report.json

# Start MCP server
memos mcp

# Version info
memos --version
```
