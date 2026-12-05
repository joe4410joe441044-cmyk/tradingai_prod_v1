"""Pinned Hyro MCP HTTP transport with discovery separated from tool calls.

The official endpoint, HTTP transport and Bearer header are configuration facts
supplied by the authenticated Hyro setup guide. Tool names and account payload
schemas are deliberately not guessed here. Importing or constructing these
classes never resolves a credential or opens a socket.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Callable, Mapping, Protocol, Sequence
from urllib.parse import urlsplit

import requests

from backend.execution.hyro_mcp_connection import HyroMcpConnectionConfig
from backend.execution.hyro_mcp_read_adapter import HyroMcpReadTransport

HYRO_OFFICIAL_MCP_ENDPOINT = "https://mcp-public.hyro.trade/mcp"
HYRO_OFFICIAL_MCP_TRANSPORT = "HTTP"
HYRO_OFFICIAL_MCP_AUTH_SCHEME = "BEARER"
MCP_HANDSHAKE_PROTOCOL_VERSION = "2025-11-25"

_SAFE_REFERENCE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")
_SAFE_TOOL_NAME = re.compile(r"^[^\x00-\x20\x7f]{1,256}$")
_MAX_TOKEN_LENGTH = 16_384
_MAX_DIAGNOSTIC_TEXT_BYTES = 250_000
_DIAGNOSTIC_TOOL_NAME = "list_challenges"
_LIST_CHALLENGES_PAYLOAD_FIELDS = frozenset(
    {"data", "page", "pageSize", "total", "totalPages"}
)
_FIXED_RESULT_FIELDS = frozenset({"structuredContent", "content", "isError"})
_FIXED_CONTENT_BLOCK_FIELDS = frozenset({"type", "text"})
_FIXED_PAYLOAD_FIELDS = frozenset(
    {
        "challenges", "items", "rows", "results", "data", "pagination",
        "page", "pageSize", "total", "totalCount", "totalItems",
        "totalPages", "hasNext", "hasNextPage", "nextPage", "nextCursor",
    }
)

# Structure-probe allowlist: only these read tools may be described by field
# name/type/count.  Unknown/dynamic keys are counted, never reproduced.
_STRUCTURE_PROBE_TOOL_NAMES = frozenset(
    {"list_positions", "list_open_orders", "get_instruments"}
)
_STRUCTURE_CONTAINER_KEYS = frozenset(
    {
        "data", "rows", "items", "result", "results", "list", "records",
        "entries", "payload", "body", "response", "positions", "position",
        "orders", "openOrders", "open_orders", "instruments", "instrument",
    }
)
_STRUCTURE_ELEMENT_KEYS = frozenset(
    {
        "symbol", "size", "side", "positionIdx", "position_idx",
        "positionMode", "position_mode", "leverage", "qty", "quantity",
        "orderId", "order_id", "orderLinkId", "order_link_id", "orderType",
        "order_type", "type", "status", "orderStatus", "order_status",
        "reduceOnly", "reduce_only", "triggerPrice", "trigger_price",
        "qtyStep", "qty_step", "minOrderQty", "min_order_qty",
        "maxOrderQty", "max_order_qty", "minNotional", "min_notional",
        "minOrderValue", "min_order_value", "minOrderNotional",
        "min_order_notional", "tickSize", "tick_size", "priceStep",
        "price_step", "category", "market", "tradingStatus",
        "trading_status", "maxLeverage", "max_leverage", "contractType",
        "contract_type",
    }
)
_STRUCTURE_PAGINATION_KEYS = frozenset(
    {
        "page", "pageSize", "page_size", "total", "totalCount", "total_count",
        "totalItems", "total_items", "totalPages", "total_pages", "hasNext",
        "has_next", "hasNextPage", "has_next_page", "nextPage", "next_page",
        "nextCursor", "next_cursor", "nextPageCursor", "next_page_cursor",
        "cursor", "limit",
    }
)
_STRUCTURE_SUCCESS_KEYS = frozenset(
    {"success", "ok", "status", "code", "retCode", "ret_code", "error", "msg", "message"}
)
_MAX_STRUCTURE_ARRAYS = 8
_MAX_STRUCTURE_ARRAY_ITEMS = 50
_STRUCTURE_SYMBOL = "BTCUSDT"

ERROR_CATEGORY_AUTH_SCOPE = "AUTH_SCOPE"
ERROR_CATEGORY_INVALID_ARGUMENT = "INVALID_ARGUMENT"
ERROR_CATEGORY_ACCOUNT_OR_STAGE = "ACCOUNT_OR_STAGE"
ERROR_CATEGORY_PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
ERROR_CATEGORY_RATE_LIMIT = "RATE_LIMIT"
ERROR_CATEGORY_UNKNOWN = "UNKNOWN"
_SAFE_ERROR_CATEGORIES = frozenset(
    {
        ERROR_CATEGORY_AUTH_SCOPE, ERROR_CATEGORY_INVALID_ARGUMENT,
        ERROR_CATEGORY_ACCOUNT_OR_STAGE, ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
        ERROR_CATEGORY_RATE_LIMIT, ERROR_CATEGORY_UNKNOWN,
    }
)
_SAFE_ERROR_CONFIDENCES = frozenset({"HIGH", "MEDIUM", "LOW", "NONE"})
_SAFE_EVIDENCE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_ERROR_CODE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_ERROR_CODE_FIELDS = ("code", "errorCode", "error_code", "retCode", "ret_code")
_ERROR_MESSAGE_FIELDS = ("message", "error", "reason", "detail")
_MAX_ERROR_SIGNAL_CHARS = 4096
_HINT_STEMS = (
    ("scope", "HINT_SCOPE"),
    ("permission", "HINT_PERMISSION"),
    ("unauthor", "HINT_UNAUTHOR"),
    ("forbidden", "HINT_FORBIDDEN"),
    ("rate limit", "HINT_RATE_LIMIT"),
    ("rate_limit", "HINT_RATE_LIMIT"),
    ("too many", "HINT_TOO_MANY"),
    ("invalid", "HINT_INVALID"),
    ("param", "HINT_PARAM"),
    ("argument", "HINT_ARGUMENT"),
    ("required", "HINT_REQUIRED"),
    ("account", "HINT_ACCOUNT"),
    ("challenge", "HINT_CHALLENGE"),
    ("stage", "HINT_STAGE"),
    ("trial", "HINT_TRIAL"),
    ("unavailable", "HINT_UNAVAILABLE"),
    ("upstream", "HINT_UPSTREAM"),
    ("internal", "HINT_INTERNAL"),
    ("timeout", "HINT_TIMEOUT"),
    ("temporar", "HINT_TEMPORAR"),
)
_HINT_CATEGORY = {
    "HINT_SCOPE": ERROR_CATEGORY_AUTH_SCOPE,
    "HINT_PERMISSION": ERROR_CATEGORY_AUTH_SCOPE,
    "HINT_UNAUTHOR": ERROR_CATEGORY_AUTH_SCOPE,
    "HINT_FORBIDDEN": ERROR_CATEGORY_AUTH_SCOPE,
    "HINT_RATE_LIMIT": ERROR_CATEGORY_RATE_LIMIT,
    "HINT_TOO_MANY": ERROR_CATEGORY_RATE_LIMIT,
    "HINT_INVALID": ERROR_CATEGORY_INVALID_ARGUMENT,
    "HINT_PARAM": ERROR_CATEGORY_INVALID_ARGUMENT,
    "HINT_ARGUMENT": ERROR_CATEGORY_INVALID_ARGUMENT,
    "HINT_REQUIRED": ERROR_CATEGORY_INVALID_ARGUMENT,
    "HINT_ACCOUNT": ERROR_CATEGORY_ACCOUNT_OR_STAGE,
    "HINT_CHALLENGE": ERROR_CATEGORY_ACCOUNT_OR_STAGE,
    "HINT_STAGE": ERROR_CATEGORY_ACCOUNT_OR_STAGE,
    "HINT_TRIAL": ERROR_CATEGORY_ACCOUNT_OR_STAGE,
    "HINT_UNAVAILABLE": ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
    "HINT_UPSTREAM": ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
    "HINT_INTERNAL": ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
    "HINT_TIMEOUT": ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
    "HINT_TEMPORAR": ERROR_CATEGORY_PROVIDER_UNAVAILABLE,
}


class _DuplicateJsonKey(ValueError):
    pass


@dataclass(frozen=True)
class HyroMcpErrorClassification:
    """Value-free classification of an MCP/HTTP/tool failure.

    Only enumerated categories, confidence, evidence labels and numeric
    protocol/HTTP codes are retained. Response text, ``error.data``, headers
    and identifiers are never stored in this object.
    """

    category: str
    confidence: str
    evidence: tuple[str, ...] = ()
    jsonrpc_code: int | None = None
    http_status: int | None = None

    def __post_init__(self) -> None:
        if self.category not in _SAFE_ERROR_CATEGORIES:
            raise ValueError("HYRO_MCP_ERROR_CATEGORY_INVALID")
        if self.confidence not in _SAFE_ERROR_CONFIDENCES:
            raise ValueError("HYRO_MCP_ERROR_CONFIDENCE_INVALID")
        if not all(isinstance(item, str) and _SAFE_EVIDENCE.fullmatch(item) for item in self.evidence):
            raise ValueError("HYRO_MCP_ERROR_EVIDENCE_INVALID")
        if self.jsonrpc_code is not None and type(self.jsonrpc_code) is not int:
            raise ValueError("HYRO_MCP_ERROR_JSONRPC_CODE_INVALID")
        if self.http_status is not None and type(self.http_status) is not int:
            raise ValueError("HYRO_MCP_ERROR_HTTP_STATUS_INVALID")

    def as_safe_dict(self) -> dict[str, object]:
        value: dict[str, object] = {
            "category": self.category,
            "confidence": self.confidence,
            "evidence": list(self.evidence),
        }
        if self.jsonrpc_code is not None:
            value["jsonrpcCode"] = self.jsonrpc_code
        if self.http_status is not None:
            value["httpStatus"] = self.http_status
        return value


class HyroMcpCredentialResolver(Protocol):
    def resolve(self, reference: str) -> str: ...


class HyroMcpHttpError(RuntimeError):
    """Safe error whose text never includes response bodies or credentials."""

    def __init__(
        self,
        safe_code: str,
        *,
        classification: HyroMcpErrorClassification | None = None,
    ) -> None:
        self.safe_code = safe_code
        self.classification = classification
        super().__init__(safe_code)


@dataclass(frozen=True)
class HyroMcpHttpConfig:
    credential_reference: str | None = field(default=None, repr=False)
    endpoint: str = HYRO_OFFICIAL_MCP_ENDPOINT
    protocol_version: str = MCP_HANDSHAKE_PROTOCOL_VERSION
    allow_network: bool = False
    timeout_seconds: float = 10.0
    max_response_bytes: int = 1_000_000
    max_tool_pages: int = 20

    def validate(self) -> None:
        if self.endpoint != HYRO_OFFICIAL_MCP_ENDPOINT:
            raise HyroMcpHttpError("HYRO_MCP_ENDPOINT_NOT_PINNED")
        parsed = urlsplit(self.endpoint)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "mcp-public.hyro.trade"
            or parsed.port is not None
            or parsed.path != "/mcp"
            or parsed.query
            or parsed.fragment
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise HyroMcpHttpError("HYRO_MCP_ENDPOINT_INVALID")
        if not self.credential_reference or not _SAFE_REFERENCE.fullmatch(self.credential_reference):
            raise HyroMcpHttpError("HYRO_MCP_CREDENTIAL_REFERENCE_MISSING")
        if not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", self.protocol_version):
            raise HyroMcpHttpError("HYRO_MCP_PROTOCOL_VERSION_INVALID")
        if type(self.allow_network) is not bool:
            raise HyroMcpHttpError("HYRO_MCP_NETWORK_GATE_INVALID")
        if isinstance(self.timeout_seconds, bool) or not isinstance(self.timeout_seconds, (int, float)):
            raise HyroMcpHttpError("HYRO_MCP_TIMEOUT_INVALID")
        if not 0 < float(self.timeout_seconds) <= 30:
            raise HyroMcpHttpError("HYRO_MCP_TIMEOUT_INVALID")
        if isinstance(self.max_response_bytes, bool) or not isinstance(self.max_response_bytes, int):
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_LIMIT_INVALID")
        if not 1 <= self.max_response_bytes <= 10_000_000:
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_LIMIT_INVALID")
        if isinstance(self.max_tool_pages, bool) or not isinstance(self.max_tool_pages, int):
            raise HyroMcpHttpError("HYRO_MCP_PAGE_LIMIT_INVALID")
        if not 1 <= self.max_tool_pages <= 100:
            raise HyroMcpHttpError("HYRO_MCP_PAGE_LIMIT_INVALID")


@dataclass(frozen=True)
class HyroMcpToolDescriptor:
    name: str
    description: str | None
    input_schema: Mapping[str, Any] | None
    output_schema: Mapping[str, Any] | None


@dataclass(frozen=True)
class HyroMcpDiscoveryResult:
    negotiated_protocol_version: str
    server_name: str | None
    server_version: str | None
    tools: tuple[HyroMcpToolDescriptor, ...]


@dataclass(frozen=True)
class HyroMcpToolResultDiagnostics:
    """Value-free metadata for a single MCP tool result envelope."""

    classification: str
    result_field_types: tuple[tuple[str, str], ...]
    unknown_result_field_count: int
    content_block_count: int | None
    content_block_types: tuple[str, ...]
    unknown_content_block_field_count: int
    payload_object_available: bool
    text_json_parsed: bool
    payload_field_types: tuple[tuple[str, str], ...]
    unknown_payload_field_count: int


@dataclass(frozen=True, repr=False)
class HyroListChallengesResult:
    """Parsed envelope with still-unconfirmed list semantics.

    Challenge values are intentionally omitted from ``repr``. The observed
    envelope establishes only field names and types; it does not establish
    item meaning, account identity, or the terminal-page contract.
    """

    data: tuple[Any, ...] = field(repr=False)
    page: int = field(repr=False)
    page_size: int = field(repr=False)
    total: int = field(repr=False)
    total_pages: int = field(repr=False)
    result_format: str
    list_completeness: str = "UNKNOWN"
    account_match: str = "UNKNOWN"

    def __repr__(self) -> str:
        return (
            "HyroListChallengesResult(<values-redacted>, "
            f"result_format={self.result_format!r}, "
            f"list_completeness={self.list_completeness!r}, "
            f"account_match={self.account_match!r})"
        )


@dataclass(frozen=True)
class HyroMcpArrayShape:
    """Value-free shape for one array discovered in a tool payload.

    Only recognised key names, value types, a capped item count, the presence
    of ``BTCUSDT`` and pagination/success markers are retained. Unknown key
    names are collapsed to ``UNKNOWN`` and are never reproduced.
    """

    location: str
    key: str
    kind: str
    length: str
    element_field_types: tuple[tuple[str, str], ...]
    unknown_element_field_count: int
    symbol_match: str


@dataclass(frozen=True)
class HyroMcpToolStructureReport:
    """Value-free description of one structure-probed MCP tool result."""

    tool_name: str
    classification: str
    payload_object_available: bool
    object_field_types: tuple[tuple[str, str], ...]
    unknown_field_count: int
    arrays: tuple[HyroMcpArrayShape, ...]
    pagination_keys: tuple[str, ...]
    success_keys: tuple[str, ...]
    symbol_btcusdt_present: str

    def as_safe_dict(self) -> dict[str, object]:
        return {
            "tool": self.tool_name,
            "classification": self.classification,
            "payloadObjectAvailable": self.payload_object_available,
            "objectFieldTypes": [list(item) for item in self.object_field_types],
            "unknownFieldCount": self.unknown_field_count,
            "arrays": [
                {
                    "location": shape.location,
                    "key": shape.key,
                    "kind": shape.kind,
                    "length": shape.length,
                    "elementFieldTypes": [list(item) for item in shape.element_field_types],
                    "unknownElementFieldCount": shape.unknown_element_field_count,
                    "symbolMatch": shape.symbol_match,
                }
                for shape in self.arrays
            ],
            "paginationKeys": list(self.pagination_keys),
            "successKeys": list(self.success_keys),
            "symbolBtcusdtPresent": self.symbol_btcusdt_present,
        }


class HyroMcpHttpTransport(HyroMcpReadTransport):
    """Streamable-HTTP preparation with an explicit network gate.

    ``initialize_and_list_tools`` performs metadata discovery only and never
    calls a tool. ``call_tool`` is for a later separately approved read phase
    and rejects every name outside the explicit constructor allowlist.
    """

    def __init__(
        self,
        config: HyroMcpHttpConfig,
        credential_resolver: HyroMcpCredentialResolver,
        *,
        allowed_tool_names: Sequence[str] = (),
        session: object | None = None,
    ) -> None:
        config.validate()
        if not hasattr(credential_resolver, "resolve"):
            raise TypeError("credential_resolver must provide resolve")
        allowed = frozenset(allowed_tool_names)
        if any(not isinstance(name, str) or not _SAFE_TOOL_NAME.fullmatch(name) for name in allowed):
            raise HyroMcpHttpError("HYRO_MCP_READ_ALLOWLIST_INVALID")
        self._config = config
        self._credential_resolver = credential_resolver
        self._allowed_tool_names = allowed
        self._session = session if session is not None else requests.Session()
        self._configure_session(self._session)
        self._request_id = 0
        self._session_id: str | None = None
        self._negotiated_version: str | None = None
        self._discovery: HyroMcpDiscoveryResult | None = None

    def __repr__(self) -> str:
        return (
            "HyroMcpHttpTransport("
            f"endpoint={HYRO_OFFICIAL_MCP_ENDPOINT!r}, "
            f"network_enabled={self._config.allow_network!r}, "
            f"allowed_tool_count={len(self._allowed_tool_names)!r})"
        )

    @staticmethod
    def _configure_session(session: object) -> None:
        for attribute, value in (("trust_env", False), ("proxies", {}), ("auth", None)):
            try:
                setattr(session, attribute, value)
            except Exception:
                pass
        headers = getattr(session, "headers", None)
        if hasattr(headers, "pop"):
            for name in ("Authorization", "Cookie"):
                try:
                    headers.pop(name, None)
                except Exception:
                    pass
        cookies = getattr(session, "cookies", None)
        if hasattr(cookies, "clear"):
            try:
                cookies.clear()
            except Exception:
                pass

    def _credential(self) -> str:
        if not self._config.allow_network:
            raise HyroMcpHttpError("HYRO_MCP_NETWORK_DISABLED")
        reference = self._config.credential_reference
        if not isinstance(reference, str):
            raise HyroMcpHttpError("HYRO_MCP_CREDENTIAL_REFERENCE_MISSING")
        try:
            token = self._credential_resolver.resolve(reference)
        except Exception:
            raise HyroMcpHttpError("HYRO_MCP_CREDENTIAL_UNAVAILABLE") from None
        if (
            not isinstance(token, str)
            or not token
            or len(token) > _MAX_TOKEN_LENGTH
            or token != token.strip()
            or any(ord(char) < 33 or ord(char) == 127 for char in token)
        ):
            raise HyroMcpHttpError("HYRO_MCP_CREDENTIAL_INVALID")
        return token

    def _headers(self, method: str) -> dict[str, str]:
        token = self._credential()
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        if method != "initialize" and self._negotiated_version:
            headers["MCP-Protocol-Version"] = self._negotiated_version
        if self._session_id:
            headers["MCP-Session-Id"] = self._session_id
        return headers

    @staticmethod
    def _header(headers: object, name: str) -> str | None:
        getter = getattr(headers, "get", None)
        if callable(getter):
            for candidate in (name, name.lower(), name.upper()):
                try:
                    value = getter(candidate)
                except Exception:
                    value = None
                if isinstance(value, str):
                    return value
        items = getattr(headers, "items", None)
        if callable(items):
            try:
                for key, value in items():
                    if isinstance(key, str) and key.lower() == name.lower() and isinstance(value, str):
                        return value
            except Exception:
                return None
        return None

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    @staticmethod
    def _http_status_classification(status: int) -> HyroMcpErrorClassification | None:
        if status in (401, 403):
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_AUTH_SCOPE, "MEDIUM", ("HTTP_AUTH_REJECTED",),
                http_status=status,
            )
        if status == 429:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_RATE_LIMIT, "MEDIUM", ("HTTP_RATE_LIMIT",),
                http_status=status,
            )
        if 500 <= status < 600:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_PROVIDER_UNAVAILABLE, "LOW", ("HTTP_SERVER_ERROR",),
                http_status=status,
            )
        return None

    @staticmethod
    def _jsonrpc_error_classification(error: object) -> HyroMcpErrorClassification:
        code = error.get("code") if isinstance(error, Mapping) else None
        if type(code) is not int:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_UNKNOWN, "NONE", ("JSONRPC_ERROR_CODE_ABSENT",),
            )
        if code in (-32600, -32602):
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_INVALID_ARGUMENT,
                "MEDIUM",
                ("JSONRPC_INVALID_REQUEST" if code == -32600 else "JSONRPC_INVALID_PARAMS",),
                jsonrpc_code=code,
            )
        if code == -32700:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_INVALID_ARGUMENT, "LOW", ("JSONRPC_PARSE_ERROR",),
                jsonrpc_code=code,
            )
        if code == -32603:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_PROVIDER_UNAVAILABLE, "LOW", ("JSONRPC_INTERNAL_ERROR",),
                jsonrpc_code=code,
            )
        if code == -32601:
            return HyroMcpErrorClassification(
                ERROR_CATEGORY_UNKNOWN, "LOW", ("JSONRPC_METHOD_NOT_FOUND",),
                jsonrpc_code=code,
            )
        return HyroMcpErrorClassification(
            ERROR_CATEGORY_UNKNOWN, "LOW", ("JSONRPC_ERROR_CODE_UNMAPPED",),
            jsonrpc_code=code,
        )

    @staticmethod
    def _hint_label(value: str) -> str | None:
        """First allowlisted stem. The source text is not retained."""

        text = value.lower()
        for stem, label in _HINT_STEMS:
            if stem in text:
                return label
        return None

    @staticmethod
    def _category_from_text(value: str) -> str | None:
        label = HyroMcpHttpTransport._hint_label(value)
        if label is None:
            return None
        return _HINT_CATEGORY[label]

    @classmethod
    def _tool_error_signals(
        cls,
        result: Mapping[str, Any],
    ) -> tuple[int | str | None, str | None]:
        payload = result.get("structuredContent")
        if not isinstance(payload, Mapping):
            content = result.get("content")
            if (
                isinstance(content, list)
                and len(content) == 1
                and isinstance(content[0], Mapping)
                and content[0].get("type") == "text"
            ):
                raw = content[0].get("text")
                if isinstance(raw, str):
                    _parse_classification, parsed = cls._strict_text_json_object(raw)
                    if isinstance(parsed, Mapping):
                        payload = parsed
                    else:
                        return None, raw[:_MAX_ERROR_SIGNAL_CHARS]
                else:
                    return None, None
            else:
                return None, None
        if not isinstance(payload, Mapping):
            return None, None
        code: int | str | None = None
        for name in _ERROR_CODE_FIELDS:
            value = payload.get(name)
            if type(value) is int:
                code = value
                break
            if isinstance(value, str) and _ERROR_CODE_PATTERN.fullmatch(value):
                code = value
                break
        message: str | None = None
        for name in _ERROR_MESSAGE_FIELDS:
            value = payload.get(name)
            if isinstance(value, str) and value:
                message = value[:_MAX_ERROR_SIGNAL_CHARS]
                break
        return code, message

    @classmethod
    def _classify_tool_error(
        cls,
        result: Mapping[str, Any],
    ) -> HyroMcpErrorClassification:
        code, message = cls._tool_error_signals(result)
        evidence = ["MCP_TOOL_IS_ERROR"]
        if type(code) is int:
            evidence.append("PROVIDER_NUMERIC_CODE_UNMAPPED")
        elif isinstance(code, str):
            evidence.append("PROVIDER_ENUM_CODE")
            category = cls._category_from_text(code)
            hint = cls._hint_label(code)
            if category is not None and hint is not None:
                return HyroMcpErrorClassification(
                    category, "MEDIUM",
                    tuple([*evidence, "PROVIDER_CODE_HINT", hint]),
                )
        if message:
            category = cls._category_from_text(message)
            hint = cls._hint_label(message)
            if category is not None and hint is not None:
                return HyroMcpErrorClassification(
                    category, "LOW", tuple([*evidence, "MESSAGE_HINT", hint]),
                )
        return HyroMcpErrorClassification(
            ERROR_CATEGORY_UNKNOWN, "NONE", tuple(evidence),
        )

    def _post(
        self,
        method: str,
        params: Mapping[str, Any] | None,
        *,
        notification: bool = False,
    ) -> Mapping[str, Any] | None:
        request_id = None if notification else self._next_id()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if request_id is not None:
            payload["id"] = request_id
        if params is not None:
            payload["params"] = dict(params)
        try:
            response = self._session.post(
                HYRO_OFFICIAL_MCP_ENDPOINT,
                json=payload,
                headers=self._headers(method),
                timeout=float(self._config.timeout_seconds),
                allow_redirects=False,
            )
        except HyroMcpHttpError:
            raise
        except requests.exceptions.Timeout:
            raise HyroMcpHttpError("HYRO_MCP_TRANSPORT_TIMEOUT") from None
        except Exception:
            raise HyroMcpHttpError("HYRO_MCP_TRANSPORT_FAILURE") from None
        status = getattr(response, "status_code", None)
        if isinstance(status, int) and 300 <= status < 400:
            raise HyroMcpHttpError("HYRO_MCP_REDIRECT_REJECTED")
        if status in (401, 403):
            raise HyroMcpHttpError(
                "HYRO_MCP_AUTH_REJECTED",
                classification=self._http_status_classification(status),
            )
        if notification and status in (200, 202, 204):
            body = getattr(response, "content", b"")
            if body in (b"", None):
                return None
        if status != 200:
            raise HyroMcpHttpError(
                "HYRO_MCP_HTTP_STATUS_REJECTED",
                classification=self._http_status_classification(status),
            )
        if method == "initialize":
            session_id = self._header(getattr(response, "headers", None), "MCP-Session-Id")
            if session_id is not None:
                if not session_id or len(session_id) > 256 or any(ord(char) < 33 or ord(char) == 127 for char in session_id):
                    raise HyroMcpHttpError("HYRO_MCP_SESSION_ID_INVALID")
                self._session_id = session_id
        message = self._decode_response(response)
        if notification:
            return None
        if message.get("id") != request_id or message.get("jsonrpc") != "2.0":
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_BINDING_INVALID")
        if "error" in message:
            raise HyroMcpHttpError(
                "HYRO_MCP_REMOTE_ERROR",
                classification=self._jsonrpc_error_classification(message.get("error")),
            )
        result = message.get("result")
        if not isinstance(result, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_INVALID")
        return result

    def _decode_response(self, response: object) -> Mapping[str, Any]:
        body = getattr(response, "content", None)
        if not isinstance(body, bytes) or len(body) > self._config.max_response_bytes:
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_INVALID")
        content_type = (self._header(getattr(response, "headers", None), "Content-Type") or "").lower()
        try:
            if "text/event-stream" in content_type:
                data_lines = [
                    line[5:].strip()
                    for line in body.decode("utf-8").splitlines()
                    if line.startswith("data:")
                ]
                if len(data_lines) != 1:
                    raise ValueError
                value = json.loads(data_lines[0])
            elif "application/json" in content_type:
                value = json.loads(body.decode("utf-8"))
            else:
                raise ValueError
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_INVALID") from None
        if not isinstance(value, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_RESPONSE_INVALID")
        return value

    def initialize_and_list_tools(self) -> HyroMcpDiscoveryResult:
        if self._discovery is not None:
            return self._discovery
        initialized = self._post(
            "initialize",
            {
                "protocolVersion": self._config.protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "tradingai-read-only-intake", "version": "1.0"},
            },
        )
        if not isinstance(initialized, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_INITIALIZE_INVALID")
        negotiated = initialized.get("protocolVersion")
        if not isinstance(negotiated, str) or not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", negotiated):
            raise HyroMcpHttpError("HYRO_MCP_INITIALIZE_INVALID")
        self._negotiated_version = negotiated
        server_info = initialized.get("serverInfo")
        server_name = server_info.get("name") if isinstance(server_info, Mapping) else None
        server_version = server_info.get("version") if isinstance(server_info, Mapping) else None
        server_name = server_name if isinstance(server_name, str) else None
        server_version = server_version if isinstance(server_version, str) else None
        self._post("notifications/initialized", None, notification=True)

        tools: list[HyroMcpToolDescriptor] = []
        cursor: str | None = None
        for _ in range(self._config.max_tool_pages):
            params = None if cursor is None else {"cursor": cursor}
            result = self._post("tools/list", params)
            if not isinstance(result, Mapping) or not isinstance(result.get("tools"), list):
                raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INVALID")
            for raw in result["tools"]:
                tools.append(self._tool_descriptor(raw))
            next_cursor = result.get("nextCursor")
            if next_cursor in (None, ""):
                break
            if not isinstance(next_cursor, str) or next_cursor == cursor:
                raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INVALID")
            cursor = next_cursor
        else:
            raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INCOMPLETE")
        names = [tool.name for tool in tools]
        if len(names) != len(set(names)):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INVALID")
        self._discovery = HyroMcpDiscoveryResult(
            negotiated,
            server_name,
            server_version,
            tuple(tools),
        )
        return self._discovery

    @staticmethod
    def _tool_descriptor(raw: object) -> HyroMcpToolDescriptor:
        if not isinstance(raw, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INVALID")
        name = raw.get("name")
        if not isinstance(name, str) or not _SAFE_TOOL_NAME.fullmatch(name):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_LIST_INVALID")
        description = raw.get("description")
        description = description if isinstance(description, str) else None
        input_schema = raw.get("inputSchema")
        output_schema = raw.get("outputSchema")
        return HyroMcpToolDescriptor(
            name,
            description,
            dict(input_schema) if isinstance(input_schema, Mapping) else None,
            dict(output_schema) if isinstance(output_schema, Mapping) else None,
        )

    def list_tools(self) -> Sequence[str]:
        return tuple(tool.name for tool in self.initialize_and_list_tools().tools)

    def call_tool(self, tool_name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        result = self._call_allowed_tool(tool_name, arguments)
        structured = result.get("structuredContent")
        if not isinstance(structured, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_SCHEMA_UNCONFIRMED")
        return dict(structured)

    def call_tool_object(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> tuple[Mapping[str, Any], str]:
        """Return one strict object from an explicitly allowed read tool.

        This applies the same duplicate-key, size, ambiguity, ``isError`` and
        dual-format checks as ``list_challenges`` while preserving the
        per-instance allowlist.
        """

        result = self._call_allowed_tool(tool_name, arguments)
        return self._list_challenges_payload_object(result, tool_name=tool_name)

    def call_tool_diagnostic(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> HyroMcpToolResultDiagnostics:
        """Inspect one allowed result without exposing keys or payload values."""

        if tool_name != _DIAGNOSTIC_TOOL_NAME:
            raise PermissionError("MCP_DIAGNOSTIC_TOOL_NOT_ALLOWED")
        return self._diagnose_tool_result(self._call_allowed_tool(tool_name, arguments))

    def call_tool_structure(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> HyroMcpToolStructureReport:
        """Describe one probe-tool result without values or dynamic key names.

        Only ``list_positions``/``list_open_orders``/``get_instruments`` are
        accepted.  The report keeps recognised field names, their value types,
        a capped array length, the presence of ``BTCUSDT`` and whether
        pagination/success markers exist.  Unknown key names are folded to a
        count or ``UNKNOWN`` and are never reproduced.
        """

        if tool_name not in _STRUCTURE_PROBE_TOOL_NAMES:
            raise PermissionError("MCP_STRUCTURE_TOOL_NOT_ALLOWED")
        result = self._call_allowed_tool(tool_name, arguments)
        return self._describe_tool_result(result, tool_name=tool_name)

    def call_list_challenges(
        self,
        arguments: Mapping[str, Any],
    ) -> HyroListChallengesResult:
        """Call only ``list_challenges`` and validate its observed envelope."""

        result = self._call_allowed_tool(_DIAGNOSTIC_TOOL_NAME, arguments)
        payload, result_format = self._list_challenges_payload_object(result)
        return self._validate_list_challenges_payload(payload, result_format)

    def _call_allowed_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        if tool_name not in self._allowed_tool_names:
            raise PermissionError("MCP_TOOL_NOT_IN_READ_ALLOWLIST")
        inventory = frozenset(self.list_tools())
        if tool_name not in inventory:
            raise HyroMcpHttpError("HYRO_MCP_ALLOWED_TOOL_NOT_ADVERTISED")
        result = self._post("tools/call", {"name": tool_name, "arguments": dict(arguments)})
        if not isinstance(result, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_RESULT_INVALID")
        return result

    @classmethod
    def _diagnose_tool_result(
        cls,
        result: Mapping[str, Any],
    ) -> HyroMcpToolResultDiagnostics:
        result_types = cls._fixed_field_types(result, _FIXED_RESULT_FIELDS)
        unknown_result_count = cls._unknown_field_count(result, _FIXED_RESULT_FIELDS)
        base = {
            "result_field_types": result_types,
            "unknown_result_field_count": unknown_result_count,
            "content_block_count": None,
            "content_block_types": (),
            "unknown_content_block_field_count": 0,
            "payload_object_available": False,
            "text_json_parsed": False,
            "payload_field_types": (),
            "unknown_payload_field_count": 0,
        }
        is_error = result.get("isError", False)
        if not isinstance(is_error, bool):
            return HyroMcpToolResultDiagnostics(
                classification="IS_ERROR_TYPE_INVALID", **base
            )
        if is_error:
            return HyroMcpToolResultDiagnostics(
                classification="TOOL_REPORTED_ERROR", **base
            )

        if "structuredContent" in result:
            structured = result.get("structuredContent")
            if not isinstance(structured, Mapping):
                return HyroMcpToolResultDiagnostics(
                    classification="STRUCTURED_CONTENT_TYPE_INVALID", **base
                )
            return HyroMcpToolResultDiagnostics(
                classification="STRUCTURED_CONTENT_OBJECT",
                **{
                    **base,
                    "payload_object_available": True,
                    "payload_field_types": cls._fixed_field_types(
                        structured, _FIXED_PAYLOAD_FIELDS
                    ),
                    "unknown_payload_field_count": cls._unknown_field_count(
                        structured, _FIXED_PAYLOAD_FIELDS
                    ),
                },
            )

        content = result.get("content")
        if not isinstance(content, list):
            return HyroMcpToolResultDiagnostics(
                classification="CONTENT_TYPE_INVALID", **base
            )
        block_types = tuple(cls._content_block_type(block) for block in content)
        block_unknown_count = sum(
            cls._unknown_field_count(block, _FIXED_CONTENT_BLOCK_FIELDS)
            if isinstance(block, Mapping)
            else 0
            for block in content
        )
        content_base = {
            **base,
            "content_block_count": len(content),
            "content_block_types": block_types,
            "unknown_content_block_field_count": block_unknown_count,
        }
        if len(content) != 1:
            return HyroMcpToolResultDiagnostics(
                classification="CONTENT_BLOCK_COUNT_INVALID", **content_base
            )
        block = content[0]
        if not isinstance(block, Mapping) or block.get("type") != "text":
            return HyroMcpToolResultDiagnostics(
                classification="CONTENT_BLOCK_TYPE_UNSUPPORTED", **content_base
            )
        text = block.get("text")
        if not isinstance(text, str):
            return HyroMcpToolResultDiagnostics(
                classification="CONTENT_TEXT_TYPE_INVALID", **content_base
            )
        parse_classification, parsed = cls._strict_text_json_object(text)
        if parsed is None:
            return HyroMcpToolResultDiagnostics(
                classification=parse_classification, **content_base
            )
        return HyroMcpToolResultDiagnostics(
            classification="CONTENT_TEXT_JSON_OBJECT",
            **{
                **content_base,
                "payload_object_available": True,
                "text_json_parsed": True,
                "payload_field_types": cls._fixed_field_types(
                    parsed, _FIXED_PAYLOAD_FIELDS
                ),
                "unknown_payload_field_count": cls._unknown_field_count(
                    parsed, _FIXED_PAYLOAD_FIELDS
                ),
            },
        )

    @classmethod
    def _describe_tool_result(
        cls,
        result: Mapping[str, Any],
        *,
        tool_name: str,
    ) -> HyroMcpToolStructureReport:
        classification, payload = cls._structure_payload_object(result)
        if payload is None:
            return HyroMcpToolStructureReport(
                tool_name=tool_name,
                classification=classification,
                payload_object_available=False,
                object_field_types=(),
                unknown_field_count=0,
                arrays=(),
                pagination_keys=(),
                success_keys=(),
                symbol_btcusdt_present="UNKNOWN",
            )
        known = (
            _STRUCTURE_CONTAINER_KEYS
            | _STRUCTURE_PAGINATION_KEYS
            | _STRUCTURE_SUCCESS_KEYS
        )
        arrays: list[HyroMcpArrayShape] = []
        for key, value in sorted(payload.items(), key=lambda item: str(item[0])):
            if len(arrays) >= _MAX_STRUCTURE_ARRAYS:
                break
            if isinstance(value, list):
                arrays.append(
                    cls._array_shape(
                        value,
                        location="TOP",
                        key=key if key in _STRUCTURE_CONTAINER_KEYS else "UNKNOWN",
                    )
                )
        for _parent, value in sorted(payload.items(), key=lambda item: str(item[0])):
            if len(arrays) >= _MAX_STRUCTURE_ARRAYS:
                break
            if not isinstance(value, Mapping):
                continue
            for child, nested in sorted(value.items(), key=lambda item: str(item[0])):
                if len(arrays) >= _MAX_STRUCTURE_ARRAYS:
                    break
                if isinstance(nested, list):
                    arrays.append(
                        cls._array_shape(
                            nested,
                            location="DEPTH_1",
                            key=child if child in _STRUCTURE_CONTAINER_KEYS else "UNKNOWN",
                        )
                    )
        matches = [shape.symbol_match for shape in arrays]
        if "BTCUSDT_PRESENT" in matches:
            symbol_present = "BTCUSDT_PRESENT"
        elif "NO_BTCUSDT" in matches:
            symbol_present = "NO_BTCUSDT"
        elif "NO_SYMBOL" in matches:
            symbol_present = "NO_SYMBOL"
        elif matches and all(match == "EMPTY" for match in matches):
            symbol_present = "EMPTY"
        else:
            symbol_present = "UNKNOWN"
        return HyroMcpToolStructureReport(
            tool_name=tool_name,
            classification=classification,
            payload_object_available=True,
            object_field_types=cls._fixed_field_types(payload, known),
            unknown_field_count=cls._unknown_field_count(payload, known),
            arrays=tuple(arrays),
            pagination_keys=tuple(
                sorted(key for key in payload if key in _STRUCTURE_PAGINATION_KEYS)
            ),
            success_keys=tuple(
                sorted(key for key in payload if key in _STRUCTURE_SUCCESS_KEYS)
            ),
            symbol_btcusdt_present=symbol_present,
        )

    @classmethod
    def _structure_payload_object(
        cls,
        result: Mapping[str, Any],
    ) -> tuple[str, Mapping[str, Any] | None]:
        if not isinstance(result, Mapping):
            return "RESULT_TYPE_INVALID", None
        is_error = result.get("isError", False)
        if not isinstance(is_error, bool):
            return "IS_ERROR_TYPE_INVALID", None
        if is_error:
            return "TOOL_REPORTED_ERROR", None

        has_structured = "structuredContent" in result
        structured = result.get("structuredContent")
        if has_structured and not isinstance(structured, Mapping):
            return "STRUCTURED_CONTENT_TYPE_INVALID", None

        content_payload: Mapping[str, Any] | None = None
        if "content" in result:
            content = result.get("content")
            if not isinstance(content, list) or len(content) != 1:
                return "CONTENT_BLOCKS_INVALID", None
            block = content[0]
            if (
                not isinstance(block, Mapping)
                or block.get("type") != "text"
                or not isinstance(block.get("text"), str)
            ):
                return "CONTENT_BLOCK_INVALID", None
            classification, content_payload = cls._strict_text_json_object(block["text"])
            if content_payload is None:
                return classification, None

        if has_structured and content_payload is not None:
            if dict(structured) != dict(content_payload):
                return "RESULT_FORMAT_CONFLICT", None
            return "STRUCTURED_AND_TEXT_EQUIVALENT", structured
        if has_structured:
            return "STRUCTURED_CONTENT_OBJECT", structured
        if content_payload is not None:
            return "CONTENT_TEXT_JSON_OBJECT", content_payload
        return "SCHEMA_UNCONFIRMED", None

    @classmethod
    def _array_shape(
        cls,
        items: list[Any],
        *,
        location: str,
        key: str,
    ) -> HyroMcpArrayShape:
        raw_length = len(items)
        length = (
            str(raw_length)
            if raw_length <= _MAX_STRUCTURE_ARRAY_ITEMS
            else f">{_MAX_STRUCTURE_ARRAY_ITEMS}"
        )
        sample = items[:_MAX_STRUCTURE_ARRAY_ITEMS]
        objects = [item for item in sample if isinstance(item, Mapping)]
        if raw_length == 0:
            kind = "empty"
        elif len(objects) == len(sample):
            kind = "object"
        elif not objects:
            kind = "scalar"
        else:
            kind = "mixed"

        if raw_length == 0:
            return HyroMcpArrayShape(location, key, kind, length, (), 0, "EMPTY")
        if not objects:
            return HyroMcpArrayShape(location, key, kind, length, (), 0, "NO_SYMBOL")

        first = objects[0]
        return HyroMcpArrayShape(
            location,
            key,
            kind,
            length,
            cls._fixed_field_types(first, _STRUCTURE_ELEMENT_KEYS),
            cls._unknown_field_count(first, _STRUCTURE_ELEMENT_KEYS),
            cls._array_symbol_match(objects),
        )

    @staticmethod
    def _array_symbol_match(objects: list[Mapping[str, Any]]) -> str:
        saw_symbol = False
        for item in objects:
            value = item.get("symbol")
            if isinstance(value, str):
                saw_symbol = True
                if value == _STRUCTURE_SYMBOL:
                    return "BTCUSDT_PRESENT"
        return "NO_BTCUSDT" if saw_symbol else "NO_SYMBOL"

    @classmethod
    def _list_challenges_payload_object(
        cls,
        result: Mapping[str, Any],
        *,
        tool_name: str | None = None,
    ) -> tuple[Mapping[str, Any], str]:
        if cls._unknown_field_count(result, _FIXED_RESULT_FIELDS):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_RESULT_FIELDS_UNCONFIRMED")
        is_error = result.get("isError", False)
        if not isinstance(is_error, bool):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_IS_ERROR_INVALID")
        if is_error:
            raise HyroMcpHttpError(
                "HYRO_MCP_TOOL_REPORTED_ERROR",
                classification=cls._classify_tool_error(result),
            )

        has_structured = "structuredContent" in result
        has_content = "content" in result
        structured = result.get("structuredContent")
        if has_structured and not isinstance(structured, Mapping):
            raise HyroMcpHttpError("HYRO_MCP_TOOL_STRUCTURED_CONTENT_INVALID")

        content_payload: Mapping[str, Any] | None = None
        if has_content:
            content = result.get("content")
            if not isinstance(content, list) or len(content) != 1:
                raise HyroMcpHttpError("HYRO_MCP_TOOL_CONTENT_BLOCKS_INVALID")
            block = content[0]
            if (
                not isinstance(block, Mapping)
                or cls._unknown_field_count(block, _FIXED_CONTENT_BLOCK_FIELDS)
                or block.get("type") != "text"
                or not isinstance(block.get("text"), str)
            ):
                raise HyroMcpHttpError("HYRO_MCP_TOOL_CONTENT_BLOCK_INVALID")
            classification, content_payload = cls._strict_text_json_object(block["text"])
            if content_payload is None:
                raise HyroMcpHttpError(f"HYRO_MCP_TOOL_{classification}")

        if has_structured and has_content:
            if dict(structured) != dict(content_payload or {}):
                raise HyroMcpHttpError("HYRO_MCP_TOOL_RESULT_FORMAT_CONFLICT")
            return structured, "STRUCTURED_AND_TEXT_EQUIVALENT"
        if has_structured:
            return structured, "STRUCTURED_CONTENT"
        if content_payload is not None:
            return content_payload, "CONTENT_TEXT_JSON_OBJECT"
        raise HyroMcpHttpError("HYRO_MCP_TOOL_SCHEMA_UNCONFIRMED")

    @classmethod
    def _validate_list_challenges_payload(
        cls,
        payload: Mapping[str, Any],
        result_format: str,
    ) -> HyroListChallengesResult:
        if frozenset(payload) != _LIST_CHALLENGES_PAYLOAD_FIELDS:
            raise HyroMcpHttpError("HYRO_MCP_LIST_CHALLENGES_FIELDS_UNCONFIRMED")
        if not isinstance(payload.get("data"), list):
            raise HyroMcpHttpError("HYRO_MCP_LIST_CHALLENGES_TYPES_INVALID")
        for name in ("page", "pageSize", "total", "totalPages"):
            if type(payload.get(name)) is not int:
                raise HyroMcpHttpError("HYRO_MCP_LIST_CHALLENGES_TYPES_INVALID")
        return HyroListChallengesResult(
            data=tuple(payload["data"]),
            page=payload["page"],
            page_size=payload["pageSize"],
            total=payload["total"],
            total_pages=payload["totalPages"],
            result_format=result_format,
        )

    @classmethod
    def _strict_text_json_object(
        cls,
        text: str,
    ) -> tuple[str, Mapping[str, Any] | None]:
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            return "CONTENT_TEXT_ENCODING_INVALID", None
        if len(encoded) > _MAX_DIAGNOSTIC_TEXT_BYTES:
            return "CONTENT_TEXT_SIZE_EXCEEDED", None
        try:
            parsed = json.loads(
                text,
                object_pairs_hook=cls._strict_json_object,
                parse_constant=cls._reject_json_constant,
            )
        except (UnicodeError, ValueError, json.JSONDecodeError):
            return "CONTENT_TEXT_JSON_INVALID", None
        if not isinstance(parsed, Mapping):
            return "CONTENT_TEXT_JSON_NOT_OBJECT", None
        return "CONTENT_TEXT_JSON_OBJECT", parsed

    @staticmethod
    def _strict_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise _DuplicateJsonKey
            result[key] = value
        return result

    @staticmethod
    def _reject_json_constant(value: str) -> None:
        raise ValueError("non-standard JSON constant")

    @staticmethod
    def _value_type(value: object) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float):
            return "number"
        if isinstance(value, str):
            return "string"
        if isinstance(value, Mapping):
            return "object"
        if isinstance(value, list):
            return "array"
        return "unknown"

    @classmethod
    def _fixed_field_types(
        cls,
        value: Mapping[str, Any],
        allowed: frozenset[str],
    ) -> tuple[tuple[str, str], ...]:
        return tuple(
            (name, cls._value_type(value[name]))
            for name in sorted(allowed)
            if name in value
        )

    @staticmethod
    def _unknown_field_count(
        value: Mapping[str, Any],
        allowed: frozenset[str],
    ) -> int:
        return sum(1 for key in value if key not in allowed)

    @staticmethod
    def _content_block_type(block: object) -> str:
        if not isinstance(block, Mapping):
            return "invalid"
        block_type = block.get("type")
        if block_type in {"text", "image", "audio", "resource"}:
            return str(block_type)
        return "unknown"


class HyroOfficialMcpHttpTransportFactory:
    """Adapter factory for the existing fail-closed connection boundary."""

    def __init__(
        self,
        credential_resolver: HyroMcpCredentialResolver,
        *,
        allow_network: bool = False,
        session_factory: Callable[[], object] | None = None,
    ) -> None:
        self._credential_resolver = credential_resolver
        self._allow_network = allow_network
        self._session_factory = session_factory

    def __call__(self, config: HyroMcpConnectionConfig) -> HyroMcpHttpTransport:
        if (
            config.server_url != HYRO_OFFICIAL_MCP_ENDPOINT
            or config.transport != HYRO_OFFICIAL_MCP_TRANSPORT
            or config.auth_scheme != HYRO_OFFICIAL_MCP_AUTH_SCHEME
            or config.tools is None
        ):
            raise HyroMcpHttpError("HYRO_MCP_OFFICIAL_CONFIG_MISMATCH")
        allowed = tuple(config.tools.by_operation().values())
        session = self._session_factory() if self._session_factory is not None else None
        return HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference=config.credential_reference,
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=self._allow_network,
            ),
            self._credential_resolver,
            allowed_tool_names=allowed,
            session=session,
        )
