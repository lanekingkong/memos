# Compression Algorithm Details

## Overview

MemOS achieves 60-95% token reduction through content-type-aware compression. Each content type uses a specialized algorithm optimized for its structure.

## Algorithms

### 1. JSON Minification (`smart_crusher`)

**When**: Content starts with `{` or `[` and parses as valid JSON.

**Technique**:
- Structure-preserving whitespace removal
- Key sorting for cache stability
- Optional key shortening for repeated patterns

**Example**:
```json
{
  "name": "test",
  "value": 123,
  "metadata": {
    "created_at": "2024-01-01"
  }
}
```
↓
```json
{"name":"test","value":123,"metadata":{"created_at":"2024-01-01"}}
```

**Savings**: 40-60% | **Reversible**: Yes (via CCR)

### 2. Code Compression (`code_compressor`)

**When**: Detected as code (def/class/import/function keywords, decorators, or braces).

**Technique**:
- Multi-line comment removal (`/* */`, `""" """`, `''' '''`)
- Single-line comment removal (`#`, `//`, `--`, `REM`)
- Docstring stripping
- Inline comment stripping (preserving string literals)
- Excessive blank line compaction

**Example**:
```python
# This is a comment
def hello():
    """Docstring."""
    return "hello"  # inline comment
```
↓
```python
def hello():
    return "hello"
```

**Savings**: 30-55% | **Reversible**: Yes (via CCR)

### 3. Log Deduplication (`log_deduplicator`)

**When**: Detected as log output (timestamps, log levels, stack traces).

**Technique**:
- Timestamp normalization
- Repeated line deduplication with count annotations
- Variable data extraction (IPs, IDs, hashes → placeholders)
- Stack trace path normalization

**Example**:
```
2024-01-01 10:00:00 [INFO] Request from 192.168.1.1
2024-01-01 10:00:01 [INFO] Request from 192.168.1.1
2024-01-01 10:00:02 [INFO] Request from 192.168.1.2
2024-01-01 10:00:02 [ERROR] Connection timeout to db.example.com:5432
```
↓
```
[INFO] Request from <IP> (x2)
[INFO] Request from <IP>
[ERROR] Connection timeout to <HOST>:<PORT>
```

**Savings**: 70-95% | **Reversible**: No

### 4. Shell Output Cleaning (`shell_cleaner`)

**When**: Starts with `$` or `#` prompt, or contains shell-specific patterns.

**Technique**:
- ANSI escape code removal
- Path normalization (home dir → `~`)
- Prompt line removal
- Progress bar / spinner line removal
- Carriage return processing

**Savings**: 50-80% | **Reversible**: No

### 5. Markdown Compaction (`markdown_compressor`)

**When**: Contains `# Heading` patterns.

**Technique**:
- Redundant whitespace removal
- Link reference deduplication
- Code block preservation
- Image alt text preservation

**Savings**: 40-60% | **Reversible**: Partially

### 6. Generic Text Compression (`text_compressor`)

**When**: Fallback for unrecognized content types.

**Technique**:
- Sentence-level deduplication
- Excessive whitespace normalization
- Very long line truncation with hash
- Repeated paragraph detection

**Savings**: 20-40% | **Reversible**: No

## CCR (Cache-Compress-Retrieve)

For content types that support reversible compression (JSON, Code), MemOS wraps the compressed output with a CCR header:

```
[CCR:hash_value] Original (N chars) available via headroom_retrieve('hash_value')
```

This enables the `headroom_retrieve()` function to recover the exact original content when needed.

## Cache Aligner

The Cache Aligner stores compression results by content hash. Identical content across sessions is served from cache without re-compression, reducing CPU usage for repeated patterns.

## Performance Characteristics

| Content Type | Typical Input | Compressed | Reduction | Time |
|-------------|--------------|------------|-----------|------|
| JSON (100KB) | 100,000 chars | 65,000 | 35% | <5ms |
| Code (50KB) | 50,000 chars | 35,000 | 30% | <3ms |
| Log (1MB) | 1,000,000 chars | 100,000 | 90% | <50ms |
| Shell (200KB) | 200,000 chars | 80,000 | 60% | <10ms |
| Markdown (30KB) | 30,000 chars | 18,000 | 40% | <3ms |
| Text (80KB) | 80,000 chars | 56,000 | 30% | <5ms |

## Configuration

```python
from memos.config import CompressionConfig

CompressionConfig(
    target_savings_ratio=0.70,     # Aim for 70% reduction
    min_content_length=10,         # Minimum chars to compress
    max_content_length=1_000_000,  # Maximum chars to process
    cache_enabled=True,            # Enable Cache Aligner
    ccr_enabled=True,              # Enable reversible CCR wrapping
)
```
