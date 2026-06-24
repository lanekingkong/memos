# MemOS MCP Integration Guide

## Overview

MemOS exposes its capabilities as MCP (Model Context Protocol) tools, making them available to any MCP-compatible client including Claude Desktop, Codex CLI, Cursor, and Continue.

## Available MCP Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `memos_remember` | Persist session context to knowledge graph | `project_path`, `session_summary`, `key_files`, `tags` |
| `memos_recall` | Recall relevant knowledge from past sessions | `query`, `project_path`, `top_k`, `node_type` |
| `memos_compress` | Compress context (60-95% reduction) | `content`, `content_type` |
| `memos_extract_skills` | Auto-generate agent skills from codebase | `project_path`, `output_dir`, `format` |
| `memos_share` | Share context with other agents | `agent_id`, `topic`, `title`, `content`, `ttl_seconds` |
| `memos_receive` | Receive shared context from other agents | `agent_id`, `topic`, `limit` |
| `memos_report` | Generate project intelligence report | `project_path` |

## Claude Desktop Integration

### Step 1: Install MemOS

```bash
pip install memos
```

### Step 2: Configure Claude Desktop

Edit `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "memos": {
      "command": "memos",
      "args": ["mcp"]
    }
  }
}
```

### Step 3: Restart Claude Desktop

MemOS MCP tools will appear in the available tools list.

### Step 4: Use in Conversation

Once connected, you can ask Claude to:

- "Use memos_recall to find info about authentication"
- "Compress this code with memos_compress"
- "Extract skills from this project with memos_extract_skills"
- "Remember this session with memos_remember"

## Codex CLI Integration

Add to your Codex CLI config:

```yaml
mcp_servers:
  memos:
    command: memos
    args: ["mcp"]
```

## Cursor Integration

Cursor supports MCP tools natively. Add MemOS to your Cursor MCP configuration in Settings → MCP.

## Advanced: Multiple Servers

You can run multiple MemOS MCP servers for different projects:

```json
{
  "mcpServers": {
    "memos-project-a": {
      "command": "memos",
      "args": ["mcp"],
      "env": {
        "MEMOS_DATA_DIR": "/path/to/project-a/.memos"
      }
    },
    "memos-project-b": {
      "command": "memos",
      "args": ["mcp"],
      "env": {
        "MEMOS_DATA_DIR": "/path/to/project-b/.memos"
      }
    }
  }
}
```

## Troubleshooting

### Tool not appearing
- Verify `memos` command works: `memos --version`
- Check MCP server logs in Claude Desktop console
- Ensure Python 3.10+ is installed

### "Module not found" error
```bash
pip install "memos[all]"
```

### Database locked error
Only one MCP server can access a `.memos` directory at a time per project.
