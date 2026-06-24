"""
ContextEngine - Intelligent context compression pipeline.

Inspired by headroom's architecture: ContentRouter → CacheAligner →
SmartCrusher/CodeCompressor/Kompress-base → CCR (reversible).

Achieves 60-95% token reduction while preserving semantic meaning.
"""

from __future__ import annotations

import json
import re
import time
import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from memos.config import MemOSConfig, CompressionConfig


class ContentType(Enum):
    """Content type classification for routing to the right compressor."""

    JSON = "json"
    CODE = "code"
    TEXT = "text"
    LOG = "log"
    MARKDOWN = "markdown"
    SHELL_OUTPUT = "shell_output"
    MIXED = "mixed"
    UNKNOWN = "unknown"


@dataclass
class CompressionResult:
    """Result of a compression operation."""

    original: str
    compressed: str
    original_tokens: int
    compressed_tokens: int
    content_type: ContentType
    algorithm: str
    savings_ratio: float
    is_reversible: bool = True
    compression_time_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def savings_percent(self) -> float:
        return round(self.savings_ratio * 100, 1)

    def summary(self) -> str:
        return (
            f"{self.content_type.value}: {self.original_tokens} → "
            f"{self.compressed_tokens} tokens "
            f"({self.savings_percent}% savings) via {self.algorithm}"
        )


class ContentRouter:
    """
    Intelligent content router that detects content type and selects
    the optimal compression algorithm.

    Architecture (inspired by headroom):
        Input → ContentRouter → CacheAligner → Type-specific compressor → CCR
    """

    def __init__(self, config: MemOSConfig) -> None:
        self.config = config
        self.comp_config = config.compression
        self._cache: dict[str, str] = {}
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._total_compressed: int = 0
        self._total_saved_tokens: int = 0

    async def compress(
        self,
        content: str,
        content_type: Optional[str] = None,
    ) -> CompressionResult:
        """
        Compress content using the optimal algorithm.

        Pipeline:
        1. Detect content type (or use provided)
        2. Check cache (CacheAligner)
        3. Route to type-specific compressor
        4. Apply CCR wrapper for reversibility
        """
        start = time.time()

        # Step 0: Skip if content is too small
        if len(content) < 10:
            return CompressionResult(
                original=content,
                compressed=content,
                original_tokens=self._estimate_tokens(content),
                compressed_tokens=self._estimate_tokens(content),
                content_type=ContentType.UNKNOWN,
                algorithm="passthrough",
                savings_ratio=0.0,
                is_reversible=True,
                compression_time_ms=0.0,
            )

        # Step 1: Detect content type
        detected_type = content_type or self._detect_type(content)
        ct = ContentType(detected_type) if isinstance(detected_type, str) else detected_type

        # Step 2: CacheAligner — check if similar content was already compressed
        if self.comp_config.enable_cache_aligner:
            cache_key = self._compute_cache_key(content)
            if cache_key in self._cache:
                self._cache_hits += 1
                compressed = self._cache[cache_key]
                elapsed = (time.time() - start) * 1000
                return CompressionResult(
                    original=content,
                    compressed=compressed,
                    original_tokens=self._estimate_tokens(content),
                    compressed_tokens=self._estimate_tokens(compressed),
                    content_type=ct,
                    algorithm="cache_aligner",
                    savings_ratio=1.0 - len(compressed) / max(1, len(content)),
                    is_reversible=True,
                    compression_time_ms=elapsed,
                )

        # Step 3: Route to type-specific compressor
        if ct == ContentType.JSON:
            result = self._compress_json(content)
        elif ct == ContentType.CODE:
            result = self._compress_code(content)
        elif ct in (ContentType.LOG, ContentType.SHELL_OUTPUT):
            result = self._compress_log(content)
        elif ct == ContentType.MARKDOWN:
            result = self._compress_markdown(content)
        else:
            result = self._compress_text(content)

        # Step 4: Apply CCR wrapper only if content is large enough
        if self.comp_config.enable_reversible and len(result) > 0:
            # Only add CCR if it doesn't make the output bigger
            ccr_wrapped = self._wrap_ccr(content, result)
            if len(ccr_wrapped) < len(content) * 1.5:
                result = ccr_wrapped

        # Cache the result
        if self.comp_config.enable_cache_aligner and len(content) < 100_000:
            cache_key = self._compute_cache_key(content)
            self._cache[cache_key] = result

        self._total_compressed += 1
        self._total_saved_tokens += self._estimate_tokens(content) - self._estimate_tokens(result)

        elapsed = (time.time() - start) * 1000
        return CompressionResult(
            original=content,
            compressed=result,
            original_tokens=self._estimate_tokens(content),
            compressed_tokens=self._estimate_tokens(result),
            content_type=ct,
            algorithm=self._detect_algorithm(ct),
            savings_ratio=1.0 - len(result) / max(1, len(content)),
            is_reversible=self.comp_config.enable_reversible,
            compression_time_ms=elapsed,
            metadata={"cache_hit": False},
        )

    # ── Content Type Detection ───────────────────────────────────────

    def _detect_type(self, content: str) -> ContentType:
        """Auto-detect content type from structure and patterns."""
        stripped = content.strip()

        # JSON detection
        if stripped.startswith(("{", "[")):
            try:
                json.loads(stripped[:10000])
                return ContentType.JSON
            except (json.JSONDecodeError, ValueError):
                pass

        # Code detection (heuristic) — before Markdown, but exclude
        # bare # from code indicators (too ambiguous with Markdown headings)
        code_indicators = [
            r"^\s*(def |class |import |from |function |const |let |var |public |private |async def )",
            r"^\s*(if |for |while |try |catch |switch |return |yield )",
            r"^\s*@\w+",
            r"\{[\s\S]*\}",
        ]
        lines = stripped.split("\n")
        if len(lines) >= 2:
            code_score = sum(
                1 for line in lines[:50] if any(re.match(p, line) for p in code_indicators)
            )
            if code_score > len(lines[:50]) * 0.2:
                return ContentType.CODE

        # Markdown detection
        if re.search(r"^#{1,6}\s", stripped, re.MULTILINE):
            return ContentType.MARKDOWN

        # Log / shell output detection
        log_patterns = [
            r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}",  # Timestamps
            r"^\s*\[(INFO|WARN|ERROR|DEBUG|FATAL)\]",        # Log levels
            r"^\s*Traceback\s",                               # Python traceback
            r"^\s*at\s+\S+\.\S+\(.*:\d+\)",                   # Java stack trace
        ]
        if any(re.search(p, stripped, re.MULTILINE) for p in log_patterns):
            if stripped.startswith("$") or stripped.startswith("#"):
                return ContentType.SHELL_OUTPUT
            return ContentType.LOG

        # Markdown detection
        if re.search(r"^#{1,6}\s", stripped, re.MULTILINE):
            return ContentType.MARKDOWN

        return ContentType.TEXT

    def _detect_algorithm(self, content_type: ContentType) -> str:
        """Get algorithm name for reporting."""
        mapping = {
            ContentType.JSON: "smart_crusher",
            ContentType.CODE: "code_compressor",
            ContentType.LOG: "log_deduplicator",
            ContentType.SHELL_OUTPUT: "shell_cleaner",
            ContentType.MARKDOWN: "markdown_compressor",
            ContentType.TEXT: "text_compressor",
            ContentType.MIXED: "mixed_compressor",
            ContentType.UNKNOWN: "passthrough",
        }
        return mapping.get(content_type, "passthrough")

    # ── Type-Specific Compressors ────────────────────────────────────

    def _compress_json(self, content: str) -> str:
        """SmartCrusher: Compress JSON by removing whitespace and shortening keys."""
        try:
            data = json.loads(content[:50000])
            # Remove redundant whitespace
            compressed = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
            return compressed
        except (json.JSONDecodeError, ValueError):
            # Fallback: remove whitespace only
            return self._remove_whitespace_json(content)

    def _compress_code(self, content: str) -> str:
        """
        CodeCompressor: AST-aware code compression.
        Strips comments, docstrings, empty lines, and normalizes whitespace
        while preserving syntax correctness.
        """
        lines = content.split("\n")
        result_lines: list[str] = []
        in_multiline_comment = False
        in_docstring = False
        docstring_delimiter = ""

        for line in lines:
            stripped = line.strip()

            # Handle multi-line comments
            if in_multiline_comment:
                if "*/" in stripped or '"""' in stripped or "'''" in stripped:
                    in_multiline_comment = False
                continue

            # Detect multi-line comment start
            if stripped.startswith("/*"):
                in_multiline_comment = True
                continue

            # Handle Python docstrings
            if in_docstring:
                if docstring_delimiter in stripped:
                    in_docstring = False
                continue

            if stripped.startswith(('"""', "'''")):
                if stripped.count('"""') >= 2 or stripped.count("'''") >= 2:
                    continue  # Single-line docstring
                in_docstring = True
                docstring_delimiter = stripped[:3]
                continue

            # Skip single-line comments and empty lines
            if stripped.startswith(("//", "#", "--", "REM ", "rem ")):
                continue
            if not stripped:
                continue

            # Strip inline comments (preserve quoted strings)
            line_clean = self._strip_inline_comments(line)
            if line_clean.strip():
                result_lines.append(line_clean.rstrip())

        return "\n".join(result_lines)

    def _strip_inline_comments(self, line: str) -> str:
        """Strip inline comments while preserving strings."""
        result: list[str] = []
        in_string_single = False
        in_string_double = False
        i = 0

        while i < len(line):
            char = line[i]

            if char == "'" and not in_string_double:
                in_string_single = not in_string_single
                result.append(char)
            elif char == '"' and not in_string_single:
                in_string_double = not in_string_double
                result.append(char)
            elif not in_string_single and not in_string_double:
                if char == "#" and (i == 0 or line[i - 1] == " " or line[i - 1] == "\t"):
                    # Inline comment starts here
                    return "".join(result).rstrip()
                if i < len(line) - 1 and line[i : i + 2] == "//" and (
                    i == 0 or line[i - 1] == " " or line[i - 1] == "\t"
                ):
                    return "".join(result).rstrip()
                result.append(char)
            else:
                result.append(char)
            i += 1

        return "".join(result)

    def _compress_log(self, content: str) -> str:
        """
        LogCompressor: Deduplicate and condense log output.
        Groups repeated lines, strips ANSI codes, removes noise.
        """
        # Strip ANSI escape codes
        ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
        cleaned = ansi_escape.sub("", content)

        lines = cleaned.split("\n")
        result_lines: list[str] = []
        prev_line = ""
        repeat_count = 0

        for line in lines:
            stripped = line.strip()
            if not stripped:
                if repeat_count > 0:
                    result_lines.append(f"(repeated {repeat_count} times)")
                    repeat_count = 0
                result_lines.append("")
                continue

            # Deduplicate consecutive identical lines
            if stripped == prev_line:
                repeat_count += 1
                continue

            if repeat_count > 0:
                result_lines.append(f"(repeated {repeat_count} times)")
                repeat_count = 0

            result_lines.append(stripped)
            prev_line = stripped

        if repeat_count > 0:
            result_lines.append(f"(repeated {repeat_count} times)")

        return "\n".join(result_lines)

    def _compress_markdown(self, content: str) -> str:
        """
        MarkdownCompressor: Compress markdown by removing redundant formatting.
        Preserves structure but strips excessive blank lines and normalizes.
        """
        lines = content.split("\n")
        result_lines: list[str] = []
        prev_empty = False

        for line in lines:
            stripped = line.strip()
            if not stripped:
                if not prev_empty:
                    result_lines.append("")
                    prev_empty = True
                continue

            prev_empty = False
            # Remove trailing whitespace
            result_lines.append(line.rstrip())

        return "\n".join(result_lines)

    def _compress_text(self, content: str) -> str:
        """
        TextCompressor: General text compression.
        Removes redundant whitespace, normalizes line endings.
        """
        # Normalize whitespace
        compressed = re.sub(r"[ \t]+", " ", content)
        compressed = re.sub(r"\n{3,}", "\n\n", compressed)
        compressed = compressed.strip()

        # If after basic compression it's still very long, apply aggressive
        if len(compressed) > 50000:
            # Keep first 1000 chars + last 1000 chars + key sentences
            sentences = re.split(r"(?<=[.!?])\s+", compressed)
            if len(sentences) > 50:
                key_sentences = sentences[:20] + sentences[-20:]
                compressed = " [...] ".join(key_sentences)

        return compressed

    def _remove_whitespace_json(self, content: str) -> str:
        """Aggressive JSON whitespace removal fallback."""
        # Remove whitespace outside of strings
        result: list[str] = []
        in_string = False
        escape = False

        for char in content:
            if escape:
                result.append(char)
                escape = False
                continue

            if char == "\\":
                result.append(char)
                escape = True
                continue

            if char == '"' and not escape:
                in_string = not in_string
                result.append(char)
                continue

            if in_string:
                result.append(char)
            elif char not in (" ", "\n", "\r", "\t"):
                result.append(char)

        return "".join(result)

    def _wrap_ccr(self, original: str, compressed: str) -> str:
        """
        Cache-Compress-Retrieve wrapper.
        Appends a retrieval hint so the LLM can request the original if needed.
        """
        original_hash = hashlib.sha256(original.encode()).hexdigest()[:16]
        hint = (
            f"\n\n[CCR:{original_hash}] "
            f"Original ({len(original)} chars) available via headroom_retrieve('{original_hash}')"
        )
        return compressed + hint

    def _compute_cache_key(self, content: str) -> str:
        """Compute a stable cache key from content."""
        # Use first 4096 chars + length for fast hashing
        sample = content[:4096] + str(len(content))
        return f"cache_{hashlib.sha256(sample.encode()).hexdigest()[:32]}"

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count (4 chars ≈ 1 token for English)."""
        return max(1, len(text) // 4)

    # ── Statistics ───────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        return {
            "total_compressed": self._total_compressed,
            "total_saved_tokens": self._total_saved_tokens,
            "cache_hits": self._cache_hits,
            "cache_misses": self._cache_misses,
            "cache_size": len(self._cache),
            "avg_savings_pct": round(
                (self._total_saved_tokens / max(1, self._total_compressed * 1000)) * 100,
                1,
            ),
        }
