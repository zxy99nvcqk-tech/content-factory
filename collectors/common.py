"""Shared schema, config loading, time-windowing, filtering, and deduplication."""

from __future__ import annotations

import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "pipeline_config.yaml"
DEFAULT_OUTPUT_ROOT = "~/Projects/cloud-ok/_内容生产"


def load_project_env() -> None:
    """Load .env from content-factory root if present (without overriding process env)."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Load pipeline_config.yaml."""
    cfg_path = path or DEFAULT_CONFIG_PATH
    with open(cfg_path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def resolve_output_root(
    config: dict[str, Any] | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
) -> Path:
    """Resolve output root with unified precedence:
    process env CONTENT_OUTPUT_ROOT > .env CONTENT_OUTPUT_ROOT > pipeline_config.yaml > default fallback.
    Uses standard python-dotenv and PyYAML parsers, and expands leading '~'.
    """
    env_val = (os.environ.get("CONTENT_OUTPUT_ROOT") or "").strip()
    if env_val:
        return Path(os.path.expanduser(env_val))

    dotenv_file = env_path if env_path is not None else (PROJECT_ROOT / ".env")
    if dotenv_file.is_file():
        dotenv_val = str(dotenv_values(dotenv_file).get("CONTENT_OUTPUT_ROOT") or "").strip()
        if dotenv_val:
            return Path(os.path.expanduser(dotenv_val))

    cfg = config if config is not None else load_config(config_path)
    paths_cfg = cfg.get("paths") or {}
    cfg_val = str(paths_cfg.get("content_output_root") or "").strip()
    raw_root = cfg_val or DEFAULT_OUTPUT_ROOT
    return Path(os.path.expanduser(raw_root))


def resolve_xhs_compliance_paths(
    factory_root: Path | None = None,
    home_dir: Path | None = None,
) -> tuple[Path, Path, Path, list[str]]:
    """Resolve XHS compliance skill directory in precedence order:
    1. XHS_COMPLIANCE_SKILL_DIR env var (if non-empty)
    2. ~/.gemini/config/skills/xiaohongshu-promo-studio
    3. <factory_root>/../video-studio/plugin/skills/video
    """
    def _inspect(skill_dir: Path) -> tuple[Path, Path, Path, list[str]]:
        skill_md = skill_dir / "SKILL.md"
        compliance_md = skill_dir / "references" / "copywriting_compliance.md"
        missing: list[str] = []
        if not skill_dir.is_dir():
            missing.append(str(skill_dir))
        if not skill_md.is_file():
            missing.append(str(skill_md))
        if not compliance_md.is_file():
            missing.append(str(compliance_md))
        return skill_dir, skill_md, compliance_md, missing

    raw_dir = (os.environ.get("XHS_COMPLIANCE_SKILL_DIR") or "").strip()
    if raw_dir:
        return _inspect(Path(os.path.expanduser(raw_dir)))

    base_home = home_dir if home_dir is not None else Path.home()
    root = factory_root if factory_root is not None else PROJECT_ROOT
    candidates = [
        base_home / ".gemini" / "config" / "skills" / "xiaohongshu-promo-studio",
        root.parent / "video-studio" / "plugin" / "skills" / "video",
    ]
    first_result: tuple[Path, Path, Path, list[str]] | None = None
    for cand in candidates:
        res = _inspect(cand)
        if first_result is None:
            first_result = res
        if not res[3]:
            return res
    assert first_result is not None
    return first_result


def get_output_dir(category_key: str, run_id: str | None = None, config: dict[str, Any] | None = None) -> Path:
    """Resolve output folder under CONTENT_OUTPUT_ROOT (or default output root)."""
    cfg = config or load_config()
    paths_cfg = cfg.get("paths") or {}
    root = resolve_output_root(cfg)
    raw_sub = str((paths_cfg.get("subdirs") or {}).get(category_key, category_key))
    sub = raw_sub.replace("\\", "/")
    base = root / sub
    return (base / run_id) if run_id else base


@dataclass
class NormalizedItem:
    """Standardized item schema shared across all 6 platform collectors."""

    platform: str
    source_id: str
    title: str
    url: str
    author: str
    published_at: str
    language: str
    content_type: str
    body: str
    top_comments: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    window_days_hit: int = 0
    query_bucket: str = ""
    raw_meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_timestamp(value: Any) -> datetime | None:
    """Parse epoch seconds/ms, ISO-8601 strings, or common date formats into UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return parse_timestamp(float(text))

    # Relative Chinese/English hints like "3天前", "2小时前", "5 days ago"
    now = datetime.now(timezone.utc)
    m_zh = re.match(r"^(\d+)\s*(分钟|小时|天|周|个月)前$", text)
    if m_zh:
        num, unit = int(m_zh.group(1)), m_zh.group(2)
        delta_map = {
            "分钟": timedelta(minutes=num),
            "小时": timedelta(hours=num),
            "天": timedelta(days=num),
            "周": timedelta(weeks=num),
            "个月": timedelta(days=num * 30),
        }
        return now - delta_map[unit]
    m_en = re.match(r"^(\d+)\s*(minute|hour|day|week|month)s?\s+ago$", text, re.I)
    if m_en:
        num, unit = int(m_en.group(1)), m_en.group(2).lower()
        delta_map = {
            "minute": timedelta(minutes=num),
            "hour": timedelta(hours=num),
            "day": timedelta(days=num),
            "week": timedelta(weeks=num),
            "month": timedelta(days=num * 30),
        }
        return now - delta_map[unit]

    normalized = text.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%a %b %d %H:%M:%S %z %Y"):
        try:
            if fmt is None:
                dt = datetime.fromisoformat(normalized)
            else:
                dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def to_iso_utc(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.astimezone(timezone.utc).isoformat()


def is_within_window(published_at: Any, window_days: int, now: datetime | None = None) -> bool:
    """Check whether published_at falls within [now - window_days, now + 1d]."""
    dt = published_at if isinstance(published_at, datetime) else parse_timestamp(published_at)
    if dt is None:
        return False
    ref = now or datetime.now(timezone.utc)
    return (ref - timedelta(days=window_days)) <= dt <= (ref + timedelta(days=1))


def detect_language(text: str) -> str:
    """Lightweight zh vs en language detector."""
    if not text:
        return "unknown"
    zh_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    alpha_chars = len(re.findall(r"[A-Za-z]", text))
    if zh_chars >= max(4, alpha_chars * 0.15):
        return "zh"
    if alpha_chars > 0:
        return "en"
    return "unknown"


def is_low_value_entertainment(
    title: str,
    body: str,
    config: dict[str, Any] | None = None,
    min_chars: int | None = None,
) -> bool:
    """Return True if item matches anti-entertainment blacklist or is too thin."""
    cfg = config or load_config()
    combined = f"{title or ''}\n{body or ''}".strip()
    compact = re.sub(r"https?://\S+|\s+", " ", combined).strip()
    threshold = min_chars if min_chars is not None else int(cfg.get("collection", {}).get("min_body_chars", 40))
    if len(compact) < threshold:
        return True

    low = combined.lower()
    blacklist = cfg.get("anti_entertainment_blacklist", {})
    for kw in blacklist.get("zh", []) + blacklist.get("en", []):
        if kw.lower() in low:
            return True
    return False


def _char_bigrams(text: str) -> set[str]:
    cleaned = re.sub(r"\W+", "", (text or "").lower())
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def jaccard_similarity(text_a: str, text_b: str) -> float:
    a = _char_bigrams(text_a)
    b = _char_bigrams(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def engagement_score(item: NormalizedItem) -> float:
    """Compute platform-agnostic engagement score for ranking duplicates/overflow."""
    m = item.metrics or {}
    likes = float(m.get("likes") or m.get("like_count") or m.get("stars") or m.get("score") or 0)
    comments = float(m.get("comments") or m.get("comment_count") or m.get("replies") or 0)
    shares = float(m.get("retweets") or m.get("shares") or m.get("collects") or m.get("forks") or 0)
    views = float(m.get("views") or 0)
    return likes + comments * 2.0 + shares * 1.5 + math.log1p(max(views, 0.0))


def deduplicate_and_diversify(
    items: list[NormalizedItem],
    max_total: int = 10,
    max_per_author: int = 2,
    max_single_type_ratio: float = 0.5,
    jaccard_threshold: float = 0.72,
) -> list[NormalizedItem]:
    """Sort by quality/engagement, remove duplicates, and enforce author/type diversity."""
    ranked = sorted(
        items,
        key=lambda x: (engagement_score(x), len(x.body or "")),
        reverse=True,
    )

    seen_urls: set[str] = set()
    seen_ids: set[str] = set()
    accepted: list[NormalizedItem] = []
    author_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    type_cap = max(2, int(math.floor(max_total * max_single_type_ratio)))

    for item in ranked:
        if len(accepted) >= max_total:
            break
        norm_url = (item.url or "").split("?")[0].rstrip("/").lower()
        if item.source_id and item.source_id in seen_ids:
            continue
        if norm_url and norm_url in seen_urls:
            continue

        author_key = (item.author or "unknown").strip().lower()
        if author_key != "unknown" and author_counts.get(author_key, 0) >= max_per_author:
            continue

        ctype = (item.content_type or "post").strip().lower()
        if type_counts.get(ctype, 0) >= type_cap and len(accepted) >= 3:
            continue

        sample = f"{item.title} {(item.body or '')[:300]}"
        if any(jaccard_similarity(sample, f"{e.title} {(e.body or '')[:300]}") >= jaccard_threshold for e in accepted):
            continue

        if item.source_id:
            seen_ids.add(item.source_id)
        if norm_url:
            seen_urls.add(norm_url)
        author_counts[author_key] = author_counts.get(author_key, 0) + 1
        type_counts[ctype] = type_counts.get(ctype, 0) + 1
        accepted.append(item)

    return accepted


def parse_queries_arg(idea: str, queries_json: str | None = None) -> dict[str, list[str]]:
    """Build or parse categorized queries (trend / workflow / pain_diff)."""
    if queries_json:
        import json

        data = json.loads(queries_json)
        if isinstance(data, dict):
            return {k: [str(v) for v in vals if str(v).strip()] for k, vals in data.items()}
        if isinstance(data, list):
            return {"general": [str(v) for v in data if str(v).strip()]}

    clean = idea.strip()
    return {
        "trend": [clean],
        "workflow": [f"{clean} workflow" if detect_language(clean) == "en" else f"{clean} 玩法"],
        "pain_diff": [f"{clean} review" if detect_language(clean) == "en" else f"{clean} 对比"],
    }


def _cli() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Content Factory shared path/config utilities")
    parser.add_argument("--print-output-root", action="store_true", help="Print resolved output root path and exit")
    parser.add_argument("--config", type=Path, default=None, help="Optional path to pipeline_config.yaml")
    parser.add_argument("--env-file", type=Path, default=None, help="Optional path to .env file")
    ns = parser.parse_args()
    if ns.print_output_root:
        print(resolve_output_root(config_path=ns.config, env_path=ns.env_file))


if __name__ == "__main__":
    _cli()
