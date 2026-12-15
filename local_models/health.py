"""Unified health probe CLI for local LLM and Image services."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from local_models.image_client import check_image_health
from local_models.llm_client import check_llm_health


def check_all_health(timeout: int = 5) -> dict[str, Any]:
    """Probe both local LLM and Image backends and aggregate status."""
    llm = check_llm_health(timeout=timeout)
    image = check_image_health(timeout=timeout)
    return {
        "ok": bool(llm.get("reachable") and image.get("reachable")),
        "llm": llm,
        "image": image,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Check health of local LLM and Image backends")
    parser.add_argument("--timeout", type=int, default=5, help="Probe timeout in seconds")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero unless both local LLM and Image backends are reachable",
    )
    ns = parser.parse_args()

    report = check_all_health(timeout=ns.timeout)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if ns.strict and not report["ok"]:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
