"""Common execution-contract bridge from the BOT strategy loop to Hyro MCP.

The engine never talks to the raw Hyro tools.  It emits the shared
``ExecutionIntent`` contract, this bridge binds it to an explicit Hyro account,
and only then the bounded MCP adapter is invoked.  There is no browser order
entry point and no KuCoin fallback: an intent that is not bound to a HYRO_MCP
external-simulation account is rejected before any transport is constructed.

Fill state is intentionally not part of the submission result.  The official
MCP inventory exposes no output schema and no fill tool, so an accepted order
stays ``fill=UNKNOWN`` until a separately confirmed evidence path exists.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from typing import Any, Callable

from backend.accounts.models import (
    AccountIdentity,
    ExecutionMode,
    ExecutionVenue,
    PropProgram,
)
from backend.prop_trading.hyro_execution_journal import (
    HyroExecutionJournal,
    HyroExecutionJournalError,
)
from backend.execution.adapter_contracts import (
    AdapterBinding,
    AdapterCapabilities,
    AdapterErrorCode,
    AdapterFailure,
    AdapterResultStatus,
    BoundCancelRequest,
    BoundCancelResult,
    BoundExecutionRequest,
    BoundExecutionResult,
    CapabilityState,
    ExecutionIntent,
    ExecutionOperation,
    OrderSide,
    OrderSubmissionResult,
    OrderType,
)
from backend.execution.hyro_mcp_trading_adapter import (
    TRADING_TOKEN_ENV,
    HyroFillState,
    HyroMcpTradingAdapter,
    HyroOrderState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingError,
)

HYRO_VENUE = "HYRO_MCP"


def hyro_default_capabilities() -> AdapterCapabilities:
    """Fail-closed capability declaration for the HYRO_MCP simulation.

    Order submission and reads are inventoried.  Fill correlation, idempotency
    and reduce-only automation are deliberately UNKNOWN, and protective
    stop orders are UNSUPPORTED, so a new entry stays blocked until a caller
    supplies an independently confirmed capability set.
    """
    return AdapterCapabilities(
        account_read=CapabilityState.SUPPORTED,
        positions_read=CapabilityState.SUPPORTED,
        orders_read=CapabilityState.SUPPORTED,
        fills_read=CapabilityState.UNKNOWN,
        order_submit=CapabilityState.SUPPORTED,
        order_cancel=CapabilityState.SUPPORTED,
        reduce_only=CapabilityState.UNKNOWN,
        stop_order=CapabilityState.UNSUPPORTED,
        client_order_id_lookup=CapabilityState.UNKNOWN,
        idempotent_submit=CapabilityState.UNKNOWN,
        instrument_rules=CapabilityState.SUPPORTED,
        server_time=CapabilityState.UNKNOWN,
        rule_snapshot_read=CapabilityState.UNKNOWN,
    )


def entry_protection_code(capabilities: AdapterCapabilities) -> AdapterErrorCode | None:
    """Fail-closed gate for a new ENTRY lacking protective / fill evidence.

    Returns the rejection code when a new entry is not protected; returns
    ``None`` when a protective order and fill confirmation are both supported.
    Evaluated at every final send boundary so even an explicit automation
    start cannot authorise an unprotected entry.
    """
    if capabilities.stop_order is CapabilityState.UNSUPPORTED:
        return AdapterErrorCode.UNSUPPORTED_CAPABILITY
    if capabilities.stop_order is not CapabilityState.SUPPORTED:
        return AdapterErrorCode.CAPABILITY_UNKNOWN
    if capabilities.fills_read is CapabilityState.UNSUPPORTED:
        return AdapterErrorCode.UNSUPPORTED_CAPABILITY
    if capabilities.fills_read is not CapabilityState.SUPPORTED:
        return AdapterErrorCode.CAPABILITY_UNKNOWN
    return None


class HyroAccountBindingError(ValueError):
    pass


class HyroExecutionAdapter:
    """ExecutionAdapter implementation for the HYRO_MCP external simulation."""

    def __init__(
        self,
        adapter: HyroMcpTradingAdapter,
        identity: AccountIdentity,
        *,
        trial_public_id: str,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        capabilities: AdapterCapabilities | None = None,
        journal: HyroExecutionJournal | None = None,
        entry_authority_check: Callable[[], str | None] | None = None,
    ) -> None:
        if not isinstance(identity, AccountIdentity):
            raise HyroAccountBindingError("HYRO_ACCOUNT_IDENTITY_REQUIRED")
        if identity.execution_venue is not ExecutionVenue.HYRO_MCP:
            raise HyroAccountBindingError("HYRO_ACCOUNT_VENUE_MISMATCH")
        if identity.execution_mode is not ExecutionMode.EXTERNAL_SIMULATION:
            raise HyroAccountBindingError("HYRO_ACCOUNT_MODE_MISMATCH")
        if identity.prop_program is not PropProgram.HYROTRADER:
            raise HyroAccountBindingError("HYRO_ACCOUNT_PROGRAM_MISMATCH")
        if not isinstance(trial_public_id, str) or not trial_public_id.strip():
            raise HyroAccountBindingError("HYRO_TRIAL_ID_UNAVAILABLE")
        self._adapter = adapter
        self._binding = AdapterBinding(identity, TRADING_TOKEN_ENV)
        self._trial_public_id = trial_public_id
        self._clock = clock
        # An explicit capability set may only be supplied by a caller that has
        # independently confirmed the capabilities (never inferred).  Absent
        # that confirmation the bridge stays fail-closed for new entries.
        self._capabilities = capabilities
        # Optional durable pre-send journal.  When present every submission is
        # preceded by an exclusive marker so a restart can never resend an
        # ambiguous prior attempt.
        self._journal = journal
        # Optional final authority re-check owned by the automation service.
        # It answers "is the account this route captured still the configured
        # account, and is the runtime lease that proves it intact?"  Any doubt
        # rejects the entry *before* the journal marker, so a blocked entry
        # never leaves a durable trace that later blocks a legitimate one.
        self._entry_authority_check = entry_authority_check
        self.last_authority_block: str | None = None
        self.last_authority_code: str | None = None

    @property
    def binding(self) -> AdapterBinding:
        return self._binding

    @property
    def capabilities(self) -> AdapterCapabilities:
        if self._capabilities is not None:
            return self._capabilities
        return hyro_default_capabilities()

    @property
    def journal(self) -> HyroExecutionJournal | None:
        return self._journal

    def submit_order(self, request: BoundExecutionRequest) -> BoundExecutionResult:
        if not isinstance(request, BoundExecutionRequest):
            raise TypeError("request must be BoundExecutionRequest")
        intent = request.intent
        if intent.account_id != self._binding.identity.account_id:
            raise HyroAccountBindingError("HYRO_ACCOUNT_IDENTITY_MISMATCH")
        if intent.operation is not ExecutionOperation.ENTRY:
            return self._failure(
                request,
                AdapterResultStatus.REJECTED,
                AdapterErrorCode.UNSUPPORTED_CAPABILITY,
            )
        if intent.reduce_only is not False:
            return self._failure(
                request,
                AdapterResultStatus.REJECTED,
                AdapterErrorCode.UNSUPPORTED_CAPABILITY,
            )
        if intent.order_type not in (OrderType.MARKET, OrderType.LIMIT):
            return self._failure(
                request,
                AdapterResultStatus.REJECTED,
                AdapterErrorCode.UNSUPPORTED_CAPABILITY,
            )
        # HIGH-1 (unprotected entry): even after an explicit automation start,
        # a new ENTRY must not cross the send boundary unless a protective
        # order and fill confirmation are both confirmed supported.
        protection_code = entry_protection_code(self.capabilities)
        if protection_code is not None:
            return self._failure(
                request, AdapterResultStatus.REJECTED, protection_code,
            )
        # HIGH-3 (authority bypass): re-validate current adapter authority at
        # this internal boundary. STOP / authority revocation leaves the
        # adapter non-RUNNING and must reject new entries here.
        if self._adapter.state is not HyroRuntimeState.RUNNING:
            return self._failure(
                request, AdapterResultStatus.REJECTED,
                AdapterErrorCode.PERMISSION_DENIED,
            )
        # M7 (account divergence): the capture is only trustworthy while the
        # configured binding still names the same account and the durable
        # runtime lease still records this runtime.  Evaluated before the
        # journal marker so a refusal leaves no durable residue.
        if self._entry_authority_check is not None:
            block = self._entry_authority_check()
            self.last_authority_block = block
            if block:
                self.last_authority_code = block
                return self._failure(
                    request, AdapterResultStatus.REJECTED,
                    AdapterErrorCode.EXECUTION_AUTHORITY_INVALID,
                )
        else:
            self.last_authority_block = None
        # Durable pre-send barrier: an unresolved prior attempt for the same
        # trial binding blocks a new submission, and the marker itself is
        # written with O_EXCL before the single transport call.
        journal = self._journal
        if journal is not None:
            try:
                blocker = journal.blocker(binding=self._journal_binding())
            except HyroExecutionJournalError:
                return self._failure(
                    request, AdapterResultStatus.REJECTED,
                    AdapterErrorCode.PRIOR_EXECUTION_UNRESOLVED,
                )
            if blocker is not None:
                return self._failure(
                    request, AdapterResultStatus.REJECTED,
                    AdapterErrorCode.PRIOR_EXECUTION_UNRESOLVED,
                )
            try:
                journal.record_started(
                    client_order_id=intent.client_order_id,
                    binding=self._journal_binding(),
                    symbol=intent.instrument_id,
                    side=intent.side.value,
                    quantity=str(intent.quantity),
                    order_type=intent.order_type.value,
                    recorded_at=self._clock(),
                )
            except FileExistsError:
                return self._failure(
                    request, AdapterResultStatus.REJECTED,
                    AdapterErrorCode.PRIOR_EXECUTION_UNRESOLVED,
                )
            except HyroExecutionJournalError:
                # Cannot prove the marker was persisted -> do not send.
                return self._failure(
                    request, AdapterResultStatus.REJECTED,
                    AdapterErrorCode.PRIOR_EXECUTION_UNRESOLVED,
                )
        try:
            hyro_order = HyroStrategyOrder(
                client_order_id=intent.client_order_id,
                symbol=intent.instrument_id,
                side=intent.side.value,
                order_type=intent.order_type.value,
                quantity=intent.quantity,
                limit_price=intent.limit_price,
                reduce_only=False,
            )
            result = self._adapter.submit_strategy_order(hyro_order)
        except (HyroTradingError, ValueError, TypeError):
            self._record_journal_result(
                intent, state="REJECTED", accepted=False,
                venue_order_id=None, safe_code="VALIDATION_FAILED",
            )
            return self._failure(
                request,
                AdapterResultStatus.REJECTED,
                AdapterErrorCode.VALIDATION_FAILED,
            )
        except Exception:
            # The transport outcome is ambiguous: keep the marker and record
            # the unknown state so a restart reconciles instead of resending.
            self._record_journal_result(
                intent, state="UNKNOWN", accepted=False,
                venue_order_id=None, safe_code="STATE_UNKNOWN",
            )
            return self._failure(
                request, AdapterResultStatus.UNKNOWN, AdapterErrorCode.STATE_UNKNOWN,
            )

        if result.state is HyroOrderState.REJECTED:
            status = AdapterResultStatus.REJECTED
        elif result.state is HyroOrderState.UNKNOWN:
            status = AdapterResultStatus.UNKNOWN
        elif result.venue_order_id:
            status = AdapterResultStatus.SUCCEEDED
        else:
            status = AdapterResultStatus.UNKNOWN
        failure = None
        if status is AdapterResultStatus.REJECTED:
            failure = AdapterFailure(AdapterErrorCode.VENUE_REJECTED)
        elif status is AdapterResultStatus.UNKNOWN:
            failure = AdapterFailure(AdapterErrorCode.STATE_UNKNOWN)
        self._record_journal_result(
            intent,
            state=result.state.value,
            accepted=status is AdapterResultStatus.SUCCEEDED,
            venue_order_id=result.venue_order_id,
            safe_code=result.safe_code,
            fill_state=result.fill_state.value,
        )
        submission = OrderSubmissionResult(
            account_id=intent.account_id,
            client_order_id=intent.client_order_id,
            status=status,
            observed_at=result.observed_at,
            venue_order_id=result.venue_order_id,
            failure=failure,
        )
        return BoundExecutionResult(request, submission)

    def _journal_binding(self) -> str:
        # The bounded runner already defines the salted trial binding key.
        from backend.prop_trading.hyro_bounded_trial_runner import (
            target_binding_key,
        )

        return target_binding_key(self._trial_public_id)

    def _record_journal_result(
        self,
        intent: ExecutionIntent,
        *,
        state: str,
        accepted: bool,
        venue_order_id: str | None,
        safe_code: str | None,
        fill_state: str = "UNKNOWN",
    ) -> None:
        journal = self._journal
        if journal is None:
            return
        try:
            journal.record_result(
                client_order_id=intent.client_order_id,
                order_state=state,
                order_accepted=accepted,
                venue_order_id=venue_order_id,
                safe_code=safe_code,
                fill_state=fill_state,
                recorded_at=self._clock(),
            )
        except HyroExecutionJournalError:
            # The pre-send marker already blocks a resend; enrichment failure
            # must never be converted into a send.
            pass

    def cancel_order(self, request: BoundCancelRequest) -> BoundCancelResult:
        # Cancellation is not automated.  No order is cancelled by STOP or by
        # an unrecognised intent.
        raise RuntimeError(AdapterErrorCode.UNSUPPORTED_CAPABILITY.value)

    def _failure(
        self,
        request: BoundExecutionRequest,
        status: AdapterResultStatus,
        code: AdapterErrorCode,
    ) -> BoundExecutionResult:
        submission = OrderSubmissionResult(
            account_id=request.intent.account_id,
            client_order_id=request.intent.client_order_id,
            status=status,
            observed_at=self._clock().astimezone(timezone.utc),
            failure=AdapterFailure(code),
        )
        return BoundExecutionResult(request, submission)


def strategy_client_order_id(
    *, trace_id: object, signal_id: object, symbol: str, side: str,
) -> str:
    """Deterministic 36-char-or-less correlation id; contains no secrets."""

    material = f"{trace_id}|{signal_id}|{symbol}|{side}".encode("utf-8")
    digest = hashlib.sha256(material).hexdigest()[:31]
    return f"hyro-{digest}"


class HyroEngineOrderSink:
    """Adapter-shaped sink installed on the existing ExecutionEngine."""

    venue = HYRO_VENUE

    def __init__(
        self,
        execution_adapter: HyroExecutionAdapter,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        client_order_id: str | None = None,
    ) -> None:
        self._adapter = execution_adapter
        self._clock = clock
        # Optional pre-send correlation id, generated and journaled by the
        # bounded coordinator before the sole submission boundary.
        self._client_order_id = client_order_id
        self.last_result: dict[str, Any] | None = None

    @property
    def execution_adapter(self) -> HyroExecutionAdapter:
        return self._adapter

    def submit_entry(
        self,
        *,
        symbol: str,
        side: str,
        quantity: object,
        price: object,
        trace_id: object,
        signal_id: object,
        runtime_symbol_context: object = None,
    ) -> dict[str, Any]:
        client_order_id = self._client_order_id or strategy_client_order_id(
            trace_id=trace_id, signal_id=signal_id,
            symbol=symbol, side=side,
        )
        intent = ExecutionIntent(
            account_id=self._adapter.binding.identity.account_id,
            client_order_id=client_order_id,
            operation=ExecutionOperation.ENTRY,
            instrument_id=symbol,
            side=OrderSide(side),
            order_type=OrderType.MARKET,
            quantity=Decimal(str(quantity)),
            reduce_only=False,
            created_at=self._clock().astimezone(timezone.utc),
        )
        request = BoundExecutionRequest(self._adapter.binding, intent)
        result = self._adapter.submit_order(request)
        status = result.result.status
        # Only an accepted or ambiguous submission crossed the send boundary.
        # A pre-send rejection must not be treated as an attempted order.
        attempted = status in (
            AdapterResultStatus.SUCCEEDED,
            AdapterResultStatus.UNKNOWN,
        )
        accepted = status is AdapterResultStatus.SUCCEEDED
        reason = None
        if not accepted:
            failure = result.result.failure
            failure_code = getattr(failure, "code", None)
            if failure_code is AdapterErrorCode.PRIOR_EXECUTION_UNRESOLVED:
                reason = "HYRO_PRIOR_EXECUTION_UNRESOLVED"
            elif failure_code is AdapterErrorCode.EXECUTION_AUTHORITY_INVALID:
                # Preserve the precise block (account mismatch, revision
                # change, lease invalid, ...) instead of a generic refusal.
                reason = (
                    getattr(self._adapter, "last_authority_code", None)
                    or "HYRO_ENTRY_AUTHORITY_INVALID"
                )
            elif status is AdapterResultStatus.UNKNOWN:
                reason = "HYRO_ORDER_RESULT_UNKNOWN_RECONCILE_REQUIRED"
            else:
                reason = "HYRO_ORDER_REJECTED"
        outcome = {
            "venue": self._adapter.binding.identity.execution_venue.value,
            "clientOrderId": intent.client_order_id,
            "orderAttempted": attempted,
            "orderAccepted": accepted,
            "orderState": status.value,
            "fillState": HyroFillState.UNKNOWN.value,
            "positionState": "UNKNOWN",
            "reason": reason,
            "traceId": trace_id,
            "runtimeSymbolContext": runtime_symbol_context,
        }
        self.last_result = outcome
        return outcome


def install_hyro_execution_route(engine: object, sink: HyroEngineOrderSink) -> bool:
    """Attach the Hyro sink to the existing engine without touching KuCoin.

    The caller must explicitly opt in.  Removing the sink restores the normal
    PAPER/LIVE path, so the existing KuCoin execution route is unchanged.
    """

    if not isinstance(sink, HyroEngineOrderSink):
        return False
    setattr(engine, "external_execution_venue", HYRO_VENUE)
    setattr(engine, "external_execution_sink", sink)
    setattr(engine, "last_external_execution", None)
    return True


def remove_hyro_execution_route(engine: object) -> None:
    setattr(engine, "external_execution_venue", None)
    setattr(engine, "external_execution_sink", None)
