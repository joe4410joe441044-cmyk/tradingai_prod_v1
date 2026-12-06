"""Unauthenticated Bybit Demo public market reads for one Hyro symbol.

Official contracts used here, and nowhere else:

* Demo REST host ``https://api-demo.bybit.com`` exposes every Market endpoint.
  Public WebSocket data is the mainnet stream and is not opened by this module.
  https://bybit-exchange.github.io/docs/v5/demo
* ``GET /v5/market/tickers`` https://bybit-exchange.github.io/docs/v5/market/tickers
* ``GET /v5/market/orderbook`` https://bybit-exchange.github.io/docs/v5/market/orderbook
* ``GET /v5/market/instruments-info``
  https://bybit-exchange.github.io/docs/v5/market/instrument
* Linear/perp quantity is the base coin
  (https://bybit-exchange.github.io/docs/v5/order/create-order,
  batch-place: "Perps, Futures & Option: always use base coin as unit").

No API key, demo key, or account binding is read or sent.  The data venue stays
``BYBIT_DEMO_PUBLIC``.  It is never renamed to the Hyro execution venue.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import urlencode

from backend.auto_market_selection.hyro_official_data import (
    BYBIT_DEMO_DATA_VENUE,
    BybitDemoMarketSnapshot,
)
from backend.auto_market_selection.provider_universe import QuantityUnit
from backend.execution.read_only_policy import BYBIT_DEMO_HOST


TICKER_PATH = "/v5/market/tickers"
ORDERBOOK_PATH = "/v5/market/orderbook"
INSTRUMENT_PATH = "/v5/market/instruments-info"
SERVER_TIME_PATH = "/v5/market/time"
PUBLIC_PATHS = frozenset({
    TICKER_PATH, ORDERBOOK_PATH, INSTRUMENT_PATH, SERVER_TIME_PATH,
})
ALLOWED_QUERY_KEYS = {
    TICKER_PATH: frozenset({"category", "symbol"}),
    ORDERBOOK_PATH: frozenset({"category", "symbol", "limit"}),
    INSTRUMENT_PATH: frozenset({"category", "symbol"}),
    SERVER_TIME_PATH: frozenset(),
}
LINEAR_CATEGORY = "linear"
PROVENANCE = "BYBIT_DEMO_PUBLIC_REST"
QUANTITY_UNIT_BASIS = (
    "BYBIT_V5_LINEAR_PERP_QTY_IS_BASE_COIN"
)


class PublicMarketError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class BybitPublicInstrumentSpec:
    """Projected instrument fields.  Raw payloads are not retained."""

    symbol: str
    category: str
    contract_type: str
    status: str
    base_coin: str
    quote_coin: str
    settle_coin: str
    qty_step: Decimal
    min_order_qty: Decimal
    max_order_qty: Optional[Decimal]
    tick_size: Decimal
    min_notional: Optional[Decimal]
    max_leverage: Optional[Decimal]
    quantity_unit: QuantityUnit
    quantity_unit_basis: str


@dataclass(frozen=True)
class PublicMarketBook:
    symbol: str
    best_bid: Decimal
    best_ask: Decimal
    bid_size: Decimal
    ask_size: Decimal
    last_price: Decimal
    turnover_24h: Optional[Decimal]
    exchange_time: Optional[datetime]
    sequence: Optional[int]
    instrument: Optional[BybitPublicInstrumentSpec]
    received_at: datetime
    data_venue: str = BYBIT_DEMO_DATA_VENUE
    provenance: str = PROVENANCE
    bid_levels: tuple = ()
    ask_levels: tuple = ()
    strategy_features: Optional[Mapping[str, Any]] = None

    def snapshot(self) -> BybitDemoMarketSnapshot:
        spec = self.instrument
        observed = self.exchange_time or self.received_at
        return BybitDemoMarketSnapshot(
            symbol=self.symbol,
            exchange_symbol=self.symbol,
            observed_at=observed,
            best_bid=self.best_bid,
            best_ask=self.best_ask,
            bid_size=self.bid_size,
            ask_size=self.ask_size,
            last_price=self.last_price,
            activity_metric=self.turnover_24h,
            sequence=self.sequence,
            data_venue=self.data_venue,
            category=spec.category if spec is not None else None,
            contract_type=spec.contract_type if spec is not None else None,
            base_asset=spec.base_coin if spec is not None else None,
            quote_asset=spec.quote_coin if spec is not None else None,
            settle_asset=spec.settle_coin if spec is not None else None,
            quantity_unit=(
                spec.quantity_unit if spec is not None else QuantityUnit.UNKNOWN
            ),
            quantity_step=spec.qty_step if spec is not None else None,
            minimum_quantity=spec.min_order_qty if spec is not None else None,
            maximum_quantity=spec.max_order_qty if spec is not None else None,
            tick_size=spec.tick_size if spec is not None else None,
            minimum_notional=spec.min_notional if spec is not None else None,
            contract_multiplier=(
                Decimal("1")
                if spec is not None
                and spec.quantity_unit is QuantityUnit.BASE_ASSET
                else None
            ),
            maximum_leverage=spec.max_leverage if spec is not None else None,
            provenance=self.provenance,
            strategy_features=dict(self.strategy_features or {}),
            parameter_authority=(
                dict(self.strategy_features.get("parameterAuthority"))
                if isinstance(self.strategy_features, Mapping)
                and isinstance(self.strategy_features.get("parameterAuthority"), Mapping)
                else None
            ),
        )


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or parsed <= 0:
        return None
    return parsed


def _text(value: object) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _envelope(body: Mapping[str, Any]) -> Mapping[str, Any]:
    if not isinstance(body, Mapping):
        raise PublicMarketError("BYBIT_PUBLIC_ENVELOPE_INVALID")
    ret_code = body.get("retCode")
    if isinstance(ret_code, bool) or not isinstance(ret_code, int):
        raise PublicMarketError("BYBIT_PUBLIC_ENVELOPE_INVALID")
    if ret_code != 0:
        raise PublicMarketError("BYBIT_PUBLIC_REJECTED")
    result = body.get("result")
    if not isinstance(result, Mapping):
        raise PublicMarketError("BYBIT_PUBLIC_RESULT_INVALID")
    return result


def _ms_time(value: object) -> Optional[datetime]:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value)
    if not text.isdigit():
        return None
    try:
        return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def parse_linear_instrument(
    body: Mapping[str, Any], *, symbol: str,
) -> BybitPublicInstrumentSpec:
    """Project one linear instrument.  Missing unit evidence stays unknown."""

    result = _envelope(body)
    if str(result.get("category") or "").lower() != LINEAR_CATEGORY:
        raise PublicMarketError("BYBIT_PUBLIC_CATEGORY_MISMATCH")
    rows = result.get("list")
    if not isinstance(rows, list):
        raise PublicMarketError("BYBIT_PUBLIC_INSTRUMENT_LIST_INVALID")
    wanted = symbol.strip().upper()
    matched = [
        row for row in rows
        if isinstance(row, Mapping)
        and str(row.get("symbol") or "").upper() == wanted
    ]
    if len(matched) != 1:
        raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_AMBIGUOUS")
    row = matched[0]
    lot = row.get("lotSizeFilter")
    price = row.get("priceFilter")
    leverage = row.get("leverageFilter")
    if not isinstance(lot, Mapping) or not isinstance(price, Mapping):
        raise PublicMarketError("BYBIT_PUBLIC_FILTER_MISSING")
    qty_step = _decimal(lot.get("qtyStep"))
    min_qty = _decimal(lot.get("minOrderQty"))
    tick = _decimal(price.get("tickSize"))
    if qty_step is None or min_qty is None or tick is None:
        raise PublicMarketError("BYBIT_PUBLIC_CONSTRAINT_MISSING")
    base = _text(row.get("baseCoin"))
    quote = _text(row.get("quoteCoin"))
    settle = _text(row.get("settleCoin"))
    contract_type = _text(row.get("contractType")) or ""
    status = _text(row.get("status")) or ""
    if not base or not quote or not settle:
        raise PublicMarketError("BYBIT_PUBLIC_ASSET_MISSING")
    quantity_unit = QuantityUnit.UNKNOWN
    basis = "UNCONFIRMED"
    if (
        contract_type == "LinearPerpetual"
        and quote == "USDT"
        and settle == "USDT"
        and wanted == f"{base}{quote}"
    ):
        quantity_unit = QuantityUnit.BASE_ASSET
        basis = QUANTITY_UNIT_BASIS
    max_leverage = None
    if isinstance(leverage, Mapping):
        max_leverage = _decimal(leverage.get("maxLeverage"))
    return BybitPublicInstrumentSpec(
        symbol=wanted,
        category=LINEAR_CATEGORY,
        contract_type=contract_type,
        status=status,
        base_coin=base,
        quote_coin=quote,
        settle_coin=settle,
        qty_step=qty_step,
        min_order_qty=min_qty,
        max_order_qty=_decimal(lot.get("maxOrderQty")),
        tick_size=tick,
        min_notional=_decimal(lot.get("minNotionalValue")),
        max_leverage=max_leverage,
        quantity_unit=quantity_unit,
        quantity_unit_basis=basis,
    )


def _level_pairs(rows: list) -> tuple:
    levels = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        price = _decimal(row[0])
        size = _decimal(row[1])
        if price is None or size is None:
            continue
        levels.append((price, size))
    return tuple(levels)


def parse_public_book(
    *,
    ticker_body: Mapping[str, Any],
    orderbook_body: Mapping[str, Any],
    instrument_body: Optional[Mapping[str, Any]],
    symbol: str,
    received_at: datetime,
) -> PublicMarketBook:
    """Merge one ticker and one top-of-book.  Sequence is never invented."""

    if received_at.tzinfo is None:
        raise PublicMarketError("BYBIT_PUBLIC_CLOCK_NAIVE")
    wanted = symbol.strip().upper()
    ticker_result = _envelope(ticker_body)
    if str(ticker_result.get("category") or "").lower() != LINEAR_CATEGORY:
        raise PublicMarketError("BYBIT_PUBLIC_CATEGORY_MISMATCH")
    rows = ticker_result.get("list")
    if not isinstance(rows, list):
        raise PublicMarketError("BYBIT_PUBLIC_TICKER_LIST_INVALID")
    tickers = [
        row for row in rows
        if isinstance(row, Mapping)
        and str(row.get("symbol") or "").upper() == wanted
    ]
    if len(tickers) != 1:
        raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_AMBIGUOUS")
    ticker = tickers[0]
    book = _envelope(orderbook_body)
    if str(book.get("s") or "").upper() != wanted:
        raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_MISMATCH")
    bids = book.get("b")
    asks = book.get("a")
    if (
        not isinstance(bids, list) or not isinstance(asks, list)
        or not bids or not asks
        or not isinstance(bids[0], list) or not isinstance(asks[0], list)
        or len(bids[0]) < 2 or len(asks[0]) < 2
    ):
        raise PublicMarketError("BYBIT_PUBLIC_BOOK_INVALID")
    bid_levels = _level_pairs(bids)
    ask_levels = _level_pairs(asks)
    best_bid = _decimal(bids[0][0])
    best_ask = _decimal(asks[0][0])
    bid_size = _decimal(bids[0][1])
    ask_size = _decimal(asks[0][1])
    last_price = _decimal(ticker.get("lastPrice"))
    if None in (best_bid, best_ask, bid_size, ask_size, last_price):
        raise PublicMarketError("BYBIT_PUBLIC_PRICE_INVALID")
    if best_ask < best_bid:
        raise PublicMarketError("BYBIT_PUBLIC_CROSSED_BOOK")
    sequence = book.get("u")
    if sequence is None:
        parsed_sequence = None
    elif isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
        raise PublicMarketError("BYBIT_PUBLIC_SEQUENCE_INVALID")
    else:
        parsed_sequence = sequence
    instrument = None
    if instrument_body is not None:
        instrument = parse_linear_instrument(instrument_body, symbol=wanted)
        if instrument.symbol != wanted:
            raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_MISMATCH")
    return PublicMarketBook(
        symbol=wanted,
        best_bid=best_bid,
        best_ask=best_ask,
        bid_size=bid_size,
        ask_size=ask_size,
        last_price=last_price,
        turnover_24h=_decimal(ticker.get("turnover24h")),
        exchange_time=_ms_time(book.get("ts")),
        sequence=parsed_sequence,
        instrument=instrument,
        received_at=received_at.astimezone(timezone.utc),
        bid_levels=bid_levels,
        ask_levels=ask_levels,
    )


class BybitPublicMarketClient:
    """Bounded public GET client.  ``allow_network`` defaults to false."""

    def __init__(
        self,
        *,
        allow_network: bool = False,
        max_requests: int = 30,
        timeout_seconds: float = 5.0,
        getter: Optional[Callable[[str, Mapping[str, str]], Mapping[str, Any]]] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if type(allow_network) is not bool:
            raise TypeError("allow_network must be bool")
        if isinstance(max_requests, bool) or not isinstance(max_requests, int):
            raise TypeError("max_requests must be int")
        if not 1 <= max_requests <= 30:
            raise ValueError("max_requests must be in 1..30")
        self.allow_network = allow_network
        self.max_requests = max_requests
        self.timeout_seconds = float(timeout_seconds)
        self._getter = getter
        self._clock = clock
        self.request_count = 0
        self.websocket_count = 0
        self.data_venue = BYBIT_DEMO_DATA_VENUE

    def _get(self, path: str, query: Mapping[str, str]) -> Mapping[str, Any]:
        if path not in PUBLIC_PATHS:
            raise PublicMarketError("BYBIT_PUBLIC_PATH_FORBIDDEN")
        allowed = ALLOWED_QUERY_KEYS[path]
        if set(query) - allowed:
            raise PublicMarketError("BYBIT_PUBLIC_QUERY_FORBIDDEN")
        if self.request_count >= self.max_requests:
            raise PublicMarketError("BYBIT_PUBLIC_HTTP_BUDGET")
        self.request_count += 1
        if self._getter is not None:
            body = self._getter(path, dict(query))
            if not isinstance(body, Mapping):
                raise PublicMarketError("BYBIT_PUBLIC_BODY_INVALID")
            return body
        if not self.allow_network:
            raise PublicMarketError("BYBIT_PUBLIC_NETWORK_DISABLED")
        return _http_get(path, query, timeout_seconds=self.timeout_seconds)

    def fetch_symbol(self, symbol: str) -> PublicMarketBook:
        wanted = symbol.strip().upper()
        if not wanted or not wanted.endswith("USDT"):
            raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_UNSUPPORTED")
        query = {"category": LINEAR_CATEGORY, "symbol": wanted}
        ticker = self._get(TICKER_PATH, query)
        book = self._get(
            ORDERBOOK_PATH, {**query, "limit": "1"},
        )
        instrument = self._get(INSTRUMENT_PATH, query)
        return parse_public_book(
            ticker_body=ticker,
            orderbook_body=book,
            instrument_body=instrument,
            symbol=wanted,
            received_at=self._clock(),
        )

    def fetch_feature_window(
        self,
        symbol: str,
        *,
        samples: int = 21,
        cadence_seconds: float = 1.0,
        sleeper: Callable[[float], None] = lambda _seconds: None,
    ) -> tuple:
        """Ticker and instrument once, then one depth-50 book per sample.

        Twenty-one samples at one second cover the existing 20-second momentum
        warmup and the 20-observation volume history.  No WebSocket is opened.
        """

        if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
            raise PublicMarketError("BYBIT_PUBLIC_SAMPLE_COUNT_INVALID")
        wanted = symbol.strip().upper()
        if not wanted or not wanted.endswith("USDT"):
            raise PublicMarketError("BYBIT_PUBLIC_SYMBOL_UNSUPPORTED")
        query = {"category": LINEAR_CATEGORY, "symbol": wanted}
        ticker = self._get(TICKER_PATH, query)
        instrument = self._get(INSTRUMENT_PATH, query)
        books = []
        for index in range(samples):
            if index:
                sleeper(cadence_seconds)
            book = self._get(ORDERBOOK_PATH, {**query, "limit": "50"})
            books.append(parse_public_book(
                ticker_body=ticker,
                orderbook_body=book,
                instrument_body=instrument,
                symbol=wanted,
                received_at=self._clock(),
            ))
        return tuple(books)

    def snapshot(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, BybitDemoMarketSnapshot]:
        """``BybitDemoMarketDataSource`` adapter.  One symbol per call budget."""

        produced = {}
        for symbol in symbols:
            book = self.fetch_symbol(symbol)
            if book.exchange_time is None:
                continue
            age = (now - book.exchange_time).total_seconds()
            if age < 0 or age > 60:
                continue
            produced[book.symbol] = book.snapshot()
        return produced


def _http_get(
    path: str, query: Mapping[str, str], *, timeout_seconds: float,
) -> Mapping[str, Any]:
    import json
    from decimal import Decimal as DecimalType

    import requests

    if path not in PUBLIC_PATHS:
        raise PublicMarketError("BYBIT_PUBLIC_PATH_FORBIDDEN")
    session = requests.Session()
    session.trust_env = False
    url = f"https://{BYBIT_DEMO_HOST}{path}"
    if query:
        url = f"{url}?{urlencode(list(query.items()))}"
    try:
        response = session.get(
            url,
            timeout=timeout_seconds,
            allow_redirects=False,
            headers={"Accept": "application/json"},
        )
    except requests.RequestException as exc:
        raise PublicMarketError("BYBIT_PUBLIC_TRANSPORT_FAILED") from exc
    finally:
        session.close()
    if response.status_code != 200 or response.is_redirect:
        raise PublicMarketError("BYBIT_PUBLIC_HTTP_STATUS")
    try:
        body = json.loads(response.content.decode("utf-8"), parse_float=DecimalType)
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise PublicMarketError("BYBIT_PUBLIC_BODY_INVALID") from exc
    if not isinstance(body, dict):
        raise PublicMarketError("BYBIT_PUBLIC_BODY_INVALID")
    return body
