"""
MemOS - Universal AI Agent Memory & Context Operating System.

The first persistent memory layer for AI agents that solves context amnesia,
auto-generates skills, compresses context by 60-95%, and provides cross-agent
shared knowledge graphs.

Core Capabilities:
    - AutoSkill: Automatically extract and generate agent skills from codebases
    - ContextEngine: Intelligent context compression with 6 compression algorithms
    - MemGraph: Persistent knowledge graph for cross-session agent memory
    - CrossAgent Bus: Multi-agent shared context and communication

Usage:
    import memos
    engine = memos.MemOSEngine(project_path="./my-project")
    engine.ingest()  # Auto-index the codebase
    compressed = engine.compress(long_context)  # Compress context by 60-95%
    skills = engine.extract_skills()  # Auto-generate agent skills
"""

__version__ = "1.0.0"
__author__ = "lanekingkong"
__license__ = "MIT"

from memos.core.engine import MemOSEngine
from memos.config import MemOSConfig, CompressionConfig, KnowledgeGraphConfig, SkillExtractionConfig, CrossAgentBusConfig
from memos.skills.extractor import SkillExtractor
from memos.compress.router import ContentRouter
from memos.graph.knowledge import MemGraphEngine
from memos.bus.shared import CrossAgentBus, SharedContext
from memos.mcp.server import MemOSMCPServer

__all__ = [
    "MemOSEngine",
    "MemOSConfig",
    "CompressionConfig",
    "KnowledgeGraphConfig",
    "SkillExtractionConfig",
    "CrossAgentBusConfig",
    "SkillExtractor",
    "ContentRouter",
    "MemGraphEngine",
    "CrossAgentBus",
    "SharedContext",
    "MemOSMCPServer",
]
