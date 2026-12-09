"""Read-only registry loader + Git metadata helper for Development Command."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_DATA_DIR = Path(__file__).resolve().parent / "data"
_REGISTRY_PATH = _DATA_DIR / "registry.json"

_REPO_ROOT = Path(__file__).resolve().parents[2]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git(*args: str, cwd: Optional[Path] = None) -> Optional[str]:
    """Run a read-only git command, returning trimmed stdout or None on failure."""
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=str(cwd or _REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if out.returncode != 0:
            return None
        return out.stdout.strip()
    except Exception:
        return None


def load_registry() -> Dict[str, Any]:
    with _REGISTRY_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def git_metadata() -> Dict[str, str]:
    if not (_REPO_ROOT / ".git").exists():
        return {"worktreeHead": "UNKNOWN", "branch": "UNKNOWN", "dirty": "false"}
    return {
        "worktreeHead": _git("rev-parse", "--short", "HEAD") or "UNKNOWN",
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD") or "UNKNOWN",
        "dirty": "true" if _git("status", "--porcelain") else "false",
    }


def build_overview() -> Dict[str, Any]:
    registry = load_registry()
    workstreams = registry.get("workstreams", [])
    integrations = registry.get("integrations", [])
    kh = registry.get("knowledgeHub", {})
    chatgpt = registry.get("chatgptBridge", {})

    return {
        "schemaVersion": registry.get("schemaVersion"),
        "generatedAt": utc_now(),
        "mode": "READ_ONLY",
        "productionVerified": registry.get("productionVerified", False),
        "git": git_metadata(),
        "counts": {
            "workstreams": len(workstreams),
            "integrations": len(integrations),
        },
        "workstreams": workstreams,
        "integrations": integrations,
        "knowledgeHub": kh,
        "chatgptBridge": chatgpt,
    }


def get_workstreams() -> List[Dict[str, Any]]:
    return load_registry().get("workstreams", [])


def get_integrations() -> List[Dict[str, Any]]:
    return load_registry().get("integrations", [])


def get_knowledge_status() -> Dict[str, Any]:
    return load_registry().get("knowledgeHub", {})


def get_chatgpt_bridge() -> Dict[str, Any]:
    return load_registry().get("chatgptBridge", {})
