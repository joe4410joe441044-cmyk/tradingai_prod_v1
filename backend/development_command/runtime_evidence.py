"""Live cross-tab runtime evidence collector (DC-04 Phase D).

Performs a read-only, GET-only sweep of the running TradingAI runtime against
the 10 DC-INT integrations. No POST, no state change, no auth bypass.

Contract status (source presence) and runtime status are kept separate:
- Source contract presence is verified by ``runtime_sweep``.
- Runtime status here is only what a live authenticated read actually shows.
  Endpoints requiring operator auth are reported UNKNOWN (we never guess or
  bypass credentials); frontend-only contracts are UNKNOWN (no API to probe).

Classification:
    PASS        all probes 2xx AND the expected contract field is present
    PARTIAL     endpoint reachable but field missing / upstream 4xx-5xx
    FAIL        probe returned a success status but contract explicitly absent
    UNKNOWN     auth required / unreachable / frontend-only / no probe
    NOT_APPLIED integration explicitly has no established contract
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.development_command.registry import load_registry, utc_now

DEFAULT_BASE_URL = os.environ.get("TRADINGAI_DC_RUNTIME_BASE_URL", "http://127.0.0.1:8001")
TIMEOUT_SECONDS = 6.0


@dataclass(frozen=True)
class Probe:
    endpoint: str
    field: Optional[str] = None
    note: str = ""


# Read-only GET probe allowlist per integration. Only these endpoints are ever
# contacted; the collector never follows user-supplied URLs.
PROBES: Dict[str, List[Probe]] = {
    "DC-INT-001": [
        Probe("/api/money-management/status", "schemaVersion"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-002": [
        Probe("/api/money-management/status", "schemaVersion"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-003": [
        Probe("/api/prop-configuration/status", "ok"),
    ],
    "DC-INT-004": [],
    "DC-INT-005": [],
    "DC-INT-006": [
        Probe("/api/bot/status", "controlAuthority"),
    ],
    "DC-INT-007": [
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-008": [
        Probe("/api/parameter-settings/status", "status"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-009": [
        Probe("/api/market-recorder/status", "ok"),
    ],
    "DC-INT-010": [],
    "DC-INT-011": [
        Probe("/api/supervisor/provider/status", "availability"),
        Probe("/api/ai-advisor/runtime", "availability"),
    ],
    "DC-INT-012": [
        Probe("/api/knowledge-hub/g12/status", "status"),
    ],
}

# Known gaps: integrations with no established contract (registry NOT_APPLIED).
NOT_APPLIED = {
    "DC-INT-010": "No established Execution Records view; trade-history is independent",
}

# Fetch function type: (url) -> (status, body, error)
Fetcher = Callable[[str], Tuple[int, str, Optional[str]]]


def _http_fetch(url: str) -> Tuple[int, str, Optional[str]]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        return exc.code, body, None
    except Exception as exc:  # URLError, timeout, refused
        return 0, "", str(exc)


def _field_present(body: str, field: Optional[str]) -> bool:
    if not field:
        return True
    if not body:
        return False
    try:
        data = json.loads(body)
    except Exception:
        return False
    return field in data


def classify_probes(results: List[Dict[str, Any]], not_applied_reason: Optional[str]) -> Tuple[str, str]:
    if not_applied_reason:
        return "NOT_APPLIED", not_applied_reason
    if not results:
        return "UNKNOWN", "no runtime API probe (frontend-only contract)"
    codes = [r["http_status"] for r in results]
    if any(c in (0,) for c in codes):
        errs = [r.get("error", "") for r in results if r["http_status"] == 0]
        return "UNKNOWN", "runtime unreachable: " + ("; ".join(errs) or "connection failed")
    auth_required = [c for c in codes if c in (401, 403)]
    if len(auth_required) == len(codes):
        return "UNKNOWN", "operator auth required (not bypassed)"
    ok = [c for c in codes if 200 <= c < 300]
    if len(ok) == len(codes):
        if all(r["contract_field_present"] for r in results):
            return "PASS", "all probes 2xx with expected contract fields"
        return "PARTIAL", "2xx but expected contract field(s) missing"
    if auth_required:
        return "PARTIAL", "partially verified; some endpoints require operator auth (not bypassed)"
    if all(400 <= c < 600 for c in codes):
        return "PARTIAL", f"upstream responded non-2xx: {codes}"
    return "PARTIAL", f"mixed probe statuses: {codes}"


def collect_runtime_evidence(
    base_url: str = DEFAULT_BASE_URL,
    fetch: Optional[Fetcher] = None,
) -> Dict[str, Any]:
    fetch = fetch or _http_fetch
    registry = load_registry()
    integrations = registry.get("integrations", [])
    verified_at = utc_now()

    endpoints = list(dict.fromkeys([
        "/api/bot/status",
        "/api/auth/status",
        *(probe.endpoint for entry in integrations
          for probe in PROBES.get(entry.get("integrationId"), [])),
    ]))
    urls = [f"{base_url}{endpoint}" for endpoint in endpoints]
    if fetch is _http_fetch:
        with ThreadPoolExecutor(max_workers=len(urls)) as pool:
            responses = dict(zip(endpoints, pool.map(fetch, urls)))
    else:
        responses = dict(zip(endpoints, map(fetch, urls)))

    # Runtime instance identity + auth posture (read-only, best-effort).
    instance = {}
    auth_status = None
    try:
        code, body, err = responses["/api/bot/status"]
        if 200 <= code < 300:
            data = json.loads(body)
            instance = {
                "runtimeInstanceId": data.get("runtimeInstanceId"),
                "status": data.get("status"),
                "execution_mode": data.get("execution_mode"),
                "real_order_allowed": data.get("real_order_allowed"),
            }
    except Exception:
        pass
    try:
        code, body, err = responses["/api/auth/status"]
        if 200 <= code < 300:
            auth_status = (json.loads(body).get("status") if body else None) or "UNKNOWN"
    except Exception:
        pass

    rows: List[Dict[str, Any]] = []
    counts = {"PASS": 0, "PARTIAL": 0, "FAIL": 0, "UNKNOWN": 0, "NOT_APPLIED": 0}

    for entry in integrations:
        iid = entry.get("integrationId")
        probes = PROBES.get(iid, [])
        results: List[Dict[str, Any]] = []
        for p in probes:
            code, body, err = responses[p.endpoint]
            results.append(
                {
                    "endpoint": p.endpoint,
                    "http_status": code,
                    "contract_field": p.field,
                    "contract_field_present": _field_present(body, p.field),
                    "error": err,
                }
            )
        runtime_status, note = classify_probes(results, NOT_APPLIED.get(iid))
        counts[runtime_status] = counts.get(runtime_status, 0) + 1
        rows.append(
            {
                "INTEGRATION_ID": iid,
                "SOURCE_TAB": entry.get("source"),
                "TARGET_TAB": entry.get("target"),
                "RUNTIME_STATUS": runtime_status,
                "RUNTIME_NOTE": note,
                "TEST_STATUS": entry.get("testStatus", "UNKNOWN"),
                "PRODUCTION_STATUS": entry.get("productionStatus", "UNKNOWN"),
                "EVIDENCE": results,
                "LAST_VERIFIED": verified_at,
            }
        )

    return {
        "generatedAt": verified_at,
        "baseUrl": base_url,
        "runtimeInstance": instance,
        "authStatus": auth_status,
        "counts": counts,
        "integrations": rows,
        "note": (
            "Read-only GET sweep only. Bot START/STOP, MM config changes, and order "
            "placement are never performed. Unauthenticated endpoints are reported "
            "UNKNOWN; credentials are never guessed."
        ),
    }
