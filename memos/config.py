"""
MemOS Configuration System.

Centralized configuration for all MemOS subsystems with sensible defaults
and environment variable overrides.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class CompressionConfig:
    """Configuration for the ContextEngine compression subsystem."""

    # Compression targets
    target_savings_ratio: float = 0.70  # Target 70% token reduction
    max_compression_time_ms: int = 500  # Max time for compression pass
    enable_reversible: bool = True      # Enable CCR (lossless compression)

    # Algorithm selection
    enable_cache_aligner: bool = True
    enable_smart_crusher: bool = True
    enable_code_compressor: bool = True
    enable_kompress_base: bool = False  # Requires ML model download

    # Content routing thresholds
    json_threshold_bytes: int = 1024    # Min size to route to JSON compressor
    code_threshold_lines: int = 50      # Min lines to route to code compressor
    text_threshold_chars: int = 2048    # Min chars to route to text compressor

    # Cache alignment
    cache_prefix_stability: float = 0.95  # How stable prefix must be for caching

    # Output shaping
    enable_output_shaper: bool = False
    output_holdout_ratio: float = 0.0   # Control group for measuring output savings

    def dict(self) -> dict:
        return {
            "target_savings_ratio": self.target_savings_ratio,
            "max_compression_time_ms": self.max_compression_time_ms,
            "enable_reversible": self.enable_reversible,
            "algorithms": {
                "cache_aligner": self.enable_cache_aligner,
                "smart_crusher": self.enable_smart_crusher,
                "code_compressor": self.enable_code_compressor,
                "kompress_base": self.enable_kompress_base,
            },
        }


@dataclass
class KnowledgeGraphConfig:
    """Configuration for the MemGraph knowledge subsystem."""

    db_type: str = "sqlite"             # sqlite, chromadb, or neo4j
    max_nodes: int = 100_000            # Max nodes before pruning
    embedding_dim: int = 768            # Embedding vector dimension
    similarity_threshold: float = 0.65  # Min similarity for recall
    max_edges_per_node: int = 50        # Max relationships per node
    ttl_days: int = 90                  # Auto-prune nodes older than this

    def dict(self) -> dict:
        return {
            "db_type": self.db_type,
            "max_nodes": self.max_nodes,
            "embedding_dim": self.embedding_dim,
            "similarity_threshold": self.similarity_threshold,
        }


@dataclass
class SkillExtractionConfig:
    """Configuration for the AutoSkill extraction subsystem."""

    min_file_size_bytes: int = 100      # Skip files smaller than this
    max_file_size_bytes: int = 1_000_000  # Skip files larger than this
    extract_tests: bool = True
    extract_docs: bool = True
    extract_configs: bool = True
    skill_format: str = "claude"        # claude, gemini, cursor, universal
    output_dir: str = ".claude/skills"  # Where to write generated skills

    def dict(self) -> dict:
        return {
            "min_file_size_bytes": self.min_file_size_bytes,
            "max_file_size_bytes": self.max_file_size_bytes,
            "extract_tests": self.extract_tests,
            "extract_docs": self.extract_docs,
            "skill_format": self.skill_format,
        }


@dataclass
class CrossAgentBusConfig:
    """Configuration for the CrossAgent Bus subsystem."""

    store_type: str = "sqlite"          # sqlite or redis
    default_ttl_seconds: int = 3600     # Default TTL for shared context
    max_message_size_bytes: int = 1_000_000
    enable_encryption: bool = False
    agent_registry_path: str = ".memos/agents.json"

    def dict(self) -> dict:
        return {
            "store_type": self.store_type,
            "default_ttl_seconds": self.default_ttl_seconds,
            "max_message_size_bytes": self.max_message_size_bytes,
        }


@dataclass
class MemOSConfig:
    """Master configuration for MemOS."""

    project_path: str = "."
    data_dir: str = ".memos"
    log_level: str = "INFO"

    compression: CompressionConfig = field(default_factory=CompressionConfig)
    knowledge_graph: KnowledgeGraphConfig = field(default_factory=KnowledgeGraphConfig)
    skill_extraction: SkillExtractionConfig = field(default_factory=SkillExtractionConfig)
    cross_agent_bus: CrossAgentBusConfig = field(default_factory=CrossAgentBusConfig)

    @classmethod
    def from_env(cls, project_path: str = ".") -> MemOSConfig:
        """Create config from environment variables."""
        return cls(
            project_path=project_path,
            data_dir=os.getenv("MEMOS_DATA_DIR", ".memos"),
            log_level=os.getenv("MEMOS_LOG_LEVEL", "INFO"),
            compression=CompressionConfig(
                target_savings_ratio=float(
                    os.getenv("MEMOS_COMPRESSION_RATIO", "0.70")
                ),
                enable_kompress_base=os.getenv("MEMOS_KOMPRESS_ENABLED", "0") == "1",
            ),
            knowledge_graph=KnowledgeGraphConfig(
                db_type=os.getenv("MEMOS_KG_DB", "sqlite"),
            ),
        )

    @classmethod
    def from_file(cls, config_path: str) -> MemOSConfig:
        """Load config from a YAML or JSON file."""
        import json
        import yaml

        path = Path(config_path)
        if not path.exists():
            return cls()

        content = path.read_text()
        if path.suffix in (".yaml", ".yml"):
            data = yaml.safe_load(content)
        else:
            data = json.loads(content)

        return cls(**data)

    def save(self, path: str) -> None:
        """Save config to file."""
        import json

        config_dict = {
            "project_path": self.project_path,
            "data_dir": self.data_dir,
            "log_level": self.log_level,
            "compression": self.compression.__dict__,
            "knowledge_graph": self.knowledge_graph.__dict__,
            "skill_extraction": self.skill_extraction.__dict__,
            "cross_agent_bus": self.cross_agent_bus.__dict__,
        }
        Path(path).write_text(json.dumps(config_dict, indent=2, ensure_ascii=False))
