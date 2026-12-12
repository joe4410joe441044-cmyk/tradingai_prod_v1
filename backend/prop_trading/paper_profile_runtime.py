"""Lifecycle and Safe Late Binding for the INTERNAL PROP PAPER PROFILE.

Activation is only possible when all of the following are true:

* a saved profile exists and its latest revision is CONFIRMED,
* the profile fields validate against the supported calculation catalog,
* the existing internal PAPER engine is available,
* the configured simulation capital matches the PAPER account's own capital,
* the operator explicitly calls ACTIVATE (and the route is CSRF protected).

The manager never creates an account, never contacts a provider, and never
starts the bot.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from threading import RLock
from typing import Any, Callable, Dict, Mapping, Optional

from .paper_loss_reader import PaperLossReader, baseline_path
from .paper_profile import (
    BINDING_BOUND,
    BINDING_DETACHED,
    BINDING_UNAVAILABLE,
    BINDING_UNBOUND,
    DAILY_METHODS,
    MAXIMUM_METHODS,
    STATUS_ACTIVE,
    STATUS_CONFIRMED,
    STATUS_DRAFT,
    STATUS_VALIDATED,
    InternalPaperProfile,
    PaperProfileError,
    build_profile_draft,
    capabilities,
    default_profile,
    require_valid,
    validate_profile_fields,
)
from .paper_profile_store import (
    PaperProfileCorruptError,
    PaperProfileRevisionConflict,
    PaperProfileStore,
    PaperProfileStoreError,
)
from .pre_breach import PaperPropAccount, ProtectionBand, _paper_context
from .runtime_binding import (
    PROP_PAPER_AUTHORITY,
    bind_internal_paper_prop_runtime,
    prop_paper_dedup_path,
)

ACCOUNT_ID = "internal-paper"
PROVIDER = "tradingai-internal"
CHALLENGE = "internal-paper"
BINDING_CODE = "PROP_PAPER"
UNBOUND_RUNTIME = {
    "accountId": ACCOUNT_ID,
    "accountContext": "PROP_CHALLENGE",
    "tradingMode": "PAPER",
    "runtimeApplicationStatus": "NOT_APPLIED",
    "evaluationStatus": "NOT_CONFIGURED",
    "dataFreshness": "UNKNOWN",
    "protectionDisplayStatus": "NOT_APPLIED",
    "entryBlockState": "INACTIVE",
    "warningState": "UNKNOWN",
    "perTradeProtectionStatus": "NOT_APPLIED",
    "stopReason": None,
    "stopRules": (),
    "releaseCondition": None,
    "restartEligibility": "NOT_REQUIRED",
}


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


def _decimal(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.00000001"))


class PaperProfileRuntime:
    def __init__(
        self,
        app,
        *,
        store: PaperProfileStore,
        engine_provider: Callable[[], Any],
        base_dir,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.app = app
        self.store = store
        self.engine_provider = engine_provider
        self.base_dir = base_dir
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = RLock()
        self.last_activation_error: Optional[str] = None

    # ------------------------------------------------------------------
    # Engine / capital
    # ------------------------------------------------------------------

    def _engine(self):
        try:
            return self.engine_provider()
        except Exception:
            return None

    def _paper_account(self) -> Dict[str, Any]:
        engine = self._engine()
        available = bool(engine is not None and _paper_context(engine))
        if not available:
            return {
                "available": False,
                "reason": "PAPER_ENGINE_UNAVAILABLE",
                "capital": None,
                "balance": None,
                "equity": None,
                "currency": "USDT",
                "source": "INTERNAL_PAPER_ENGINE",
            }
        portfolio = getattr(engine, "portfolio", None)
        if portfolio is None:
            return {
                "available": False,
                "reason": "PAPER_PORTFOLIO_UNAVAILABLE",
                "capital": None,
                "balance": None,
                "equity": None,
                "currency": "USDT",
                "source": "INTERNAL_PAPER_ENGINE",
            }
        try:
            initial = _decimal(portfolio.initial_balance)
            balance = _decimal(portfolio.balance)
            unrealized = _decimal(getattr(engine, "unrealized_pnl", 0) or 0)
            return {
                "available": True,
                "reason": None,
                "capital": format(initial.quantize(Decimal("0.01")), "f"),
                "balance": format(balance.quantize(Decimal("0.01")), "f"),
                "equity": format((balance + unrealized).quantize(Decimal("0.01")), "f"),
                "currency": "USDT",
                "source": "INTERNAL_PAPER_ENGINE",
            }
        except (ArithmeticError, ValueError):
            return {
                "available": False,
                "reason": "PAPER_ACCOUNT_UNREADABLE",
                "capital": None,
                "balance": None,
                "equity": None,
                "currency": "USDT",
                "source": "INTERNAL_PAPER_ENGINE",
            }

    # ------------------------------------------------------------------
    # Read model
    # ------------------------------------------------------------------

    def _service(self):
        return getattr(getattr(self.app, "state", None), "prop_paper_protection", None)

    def _runtime_projection(self) -> Dict[str, Any]:
        service = self._service()
        if service is None:
            return dict(UNBOUND_RUNTIME)
        try:
            projection = service.status()
        except Exception:
            return {**UNBOUND_RUNTIME, "runtimeApplicationStatus": "NOT_APPLIED", "dataFreshness": "UNKNOWN"}
        if not isinstance(projection, dict):
            return dict(UNBOUND_RUNTIME)
        return projection

    def status(self) -> Dict[str, Any]:
        with self.lock:
            try:
                profile = self.store.load()
            except PaperProfileCorruptError:
                return {
                    "ok": False,
                    "code": "PROFILE_CORRUPT",
                    "profile": None,
                    "profileStatus": "CORRUPT",
                    "runtime": dict(UNBOUND_RUNTIME),
                    "runtimeBindingState": BINDING_UNBOUND,
                    "runtimeBindingReason": "PROFILE_CORRUPT",
                    "capabilities": capabilities(),
                    "externalContract": self._external_contract(),
                }
            except PaperProfileStoreError:
                return {
                    "ok": False,
                    "code": "PROFILE_UNAVAILABLE",
                    "profile": None,
                    "profileStatus": "UNAVAILABLE",
                    "runtime": dict(UNBOUND_RUNTIME),
                    "runtimeBindingState": BINDING_UNBOUND,
                    "runtimeBindingReason": "PROFILE_UNAVAILABLE",
                    "capabilities": capabilities(),
                    "externalContract": self._external_contract(),
                }
            effective = profile or default_profile(now=self.clock())
            errors = validate_profile_fields(effective)
            paper = self._paper_account()
            service = self._service()
            binding = BINDING_BOUND if service is not None else (
                profile.runtime_binding_state if profile is not None else BINDING_UNBOUND
            )
            blockers = self._blockers(effective, errors, paper, service)
            profile_matches_runtime = True
            if service is not None and profile is not None:
                profile_matches_runtime = (
                    profile.activated_revision == profile.profile_revision
                    and getattr(service.account, "version", None) == self._account_version(profile)
                )
            return {
                "ok": True,
                "profile": effective.to_dict(),
                "profileConfigured": profile is not None,
                "profileStatus": effective.profile_status if profile is not None else "NOT_CONFIGURED",
                "profileRevision": effective.profile_revision,
                "validatedRevision": effective.validated_revision,
                "confirmedRevision": effective.confirmed_revision,
                "activatedRevision": effective.activated_revision,
                "activationGeneration": effective.activation_generation,
                "activationTimestamp": (
                    effective.activation_timestamp.isoformat() if effective.activation_timestamp else None
                ),
                "runtimeBindingState": binding,
                "runtimeBindingReason": (
                    None if service is not None else (effective.runtime_binding_reason if profile is not None else "NO_PROFILE")
                ),
                "profileRuntimeMatch": profile_matches_runtime,
                "runtime": self._runtime_projection(),
                "validation": {
                    "valid": not errors,
                    "errors": errors,
                    "blockers": blockers,
                    "simulationCapitalValid": "simulationCapital" not in errors,
                    "lossLimitValuesValid": not any(
                        key in errors for key in ("dailyLossLimit", "maximumLossLimit", "maxLossPerTrade")
                    ),
                    "calculationMethodSupported": not any(
                        key in errors for key in ("dailyLossMethod", "maximumLossMethod")
                    ),
                    "resetTimeValid": "dailyResetTime" not in errors,
                    "timezoneValid": "timezone" not in errors,
                    "profileConfirmed": effective.confirmed,
                    "paperEngineAvailable": paper["available"],
                    "propPaperAuthorityAllowed": paper["available"] and not errors,
                },
                "activationEligible": not blockers,
                "capabilities": capabilities(),
                "paperAccount": paper,
                "externalContract": self._external_contract(),
            }

    def _external_contract(self) -> Dict[str, Any]:
        return {
            "verificationStatus": "UNVERIFIED",
            "requiredForInternalPaper": False,
            "note": (
                "External PROP contract verification is an independent authority. "
                "It is never inferred from, and never required for, this internal PAPER profile."
            ),
        }

    def _blockers(self, profile, errors, paper, service) -> list[str]:
        blockers: list[str] = []
        if errors:
            blockers.append("PROFILE_FIELDS_INVALID")
        if profile.simulation_capital is None:
            blockers.append("SIMULATION_CAPITAL_NOT_SET")
        if not paper["available"]:
            blockers.append("PAPER_ENGINE_UNAVAILABLE")
        elif profile.simulation_capital is not None:
            capital = _decimal(paper["capital"])
            if capital != profile.simulation_capital.quantize(Decimal("0.01")):
                blockers.append("SIMULATION_CAPITAL_MISMATCH")
        if not profile.confirmed:
            blockers.append("PROFILE_NOT_CONFIRMED")
        if service is not None and profile.profile_status != STATUS_ACTIVE:
            blockers.append("PROFILE_RUNTIME_MISMATCH")
        return blockers

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def save_draft(self, payload: Mapping[str, Any], expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._load_strict()
            current_revision = current.profile_revision if current is not None else 0
            if type(expected_revision) is not int or expected_revision != current_revision:
                raise PaperProfileRevisionConflict(current_revision)
            draft = build_profile_draft(
                payload,
                revision=current_revision + 1,
                existing=current,
                now=self.clock(),
            )
            self.store.save(draft)
            return self.status()

    def validate(self, expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._require_revision(expected_revision)
            errors = validate_profile_fields(current)
            if errors:
                first = next(iter(errors.items()))
                raise PaperProfileError("PROFILE_INVALID", first[1], first[0])
            updated = current.with_changes(
                profile_status=STATUS_VALIDATED,
                validated_revision=current.profile_revision,
                updated_at=_utc(self.clock()),
            )
            self.store.save(updated)
            return self.status()

    def confirm(self, expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._require_revision(expected_revision)
            if current.validated_revision != current.profile_revision:
                raise PaperProfileError(
                    "PROFILE_NOT_VALIDATED",
                    "validate the current revision before confirming it",
                )
            errors = validate_profile_fields(current)
            if errors:
                first = next(iter(errors.items()))
                raise PaperProfileError("PROFILE_INVALID", first[1], first[0])
            updated = current.with_changes(
                profile_status=STATUS_CONFIRMED,
                confirmed_revision=current.profile_revision,
                updated_at=_utc(self.clock()),
            )
            self.store.save(updated)
            return self.status()

    def activate(self, expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._require_revision(expected_revision)
            if not current.confirmed:
                raise PaperProfileError(
                    "PROFILE_NOT_CONFIRMED",
                    "only a confirmed profile revision can be activated",
                )
            errors = validate_profile_fields(current)
            if errors:
                first = next(iter(errors.items()))
                raise PaperProfileError("PROFILE_INVALID", first[1], first[0])
            paper = self._paper_account()
            if not paper["available"]:
                raise PaperProfileError(
                    "PAPER_ENGINE_UNAVAILABLE",
                    "the internal PAPER engine is not running",
                )
            if _decimal(paper["capital"]) != current.simulation_capital.quantize(Decimal("0.01")):
                raise PaperProfileError(
                    "SIMULATION_CAPITAL_MISMATCH",
                    "simulation capital must match the internal PAPER account",
                    "simulationCapital",
                )
            if current.profile_status == STATUS_ACTIVE and self._service() is not None:
                if current.activated_revision == current.profile_revision:
                    return self.status()
            self._bind(current)
            return self.status()

    def deactivate(self, expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._require_revision(expected_revision)
            self.detach()
            next_status = STATUS_CONFIRMED if current.confirmed else STATUS_DRAFT
            updated = current.with_changes(
                profile_status=next_status,
                runtime_binding_state=BINDING_DETACHED,
                runtime_binding_reason="OPERATOR_DEACTIVATED",
                updated_at=_utc(self.clock()),
            )
            self.store.save(updated)
            return self.status()

    def restart(self, expected_revision: int) -> Dict[str, Any]:
        with self.lock:
            current = self._require_revision(expected_revision)
            service = self._service()
            if service is None:
                raise PaperProfileError("RUNTIME_NOT_BOUND", "no bound PROP PAPER runtime")
            if current.activated_revision != current.profile_revision:
                raise PaperProfileError(
                    "PROFILE_NOT_ACTIVE",
                    "the confirmed profile revision is not the active revision",
                )
            service.restart(service.account.account_id, service.revision)
            return self.status()

    def restore(self) -> Optional[str]:
        """Re-bind a previously ACTIVE profile after a process restart."""

        with self.lock:
            try:
                current = self.store.load()
            except PaperProfileStoreError:
                return "PROFILE_UNAVAILABLE"
            if current is None:
                return None
            if current.profile_status != STATUS_ACTIVE:
                return None
            if current.runtime_binding_state not in (BINDING_BOUND, BINDING_UNAVAILABLE):
                return None
            if not current.confirmed:
                return "PROFILE_NOT_CONFIRMED"
            paper = self._paper_account()
            if not paper["available"]:
                self.store.save(
                    current.with_changes(
                        runtime_binding_state=BINDING_UNAVAILABLE,
                        runtime_binding_reason="PAPER_ENGINE_UNAVAILABLE",
                        updated_at=_utc(self.clock()),
                    )
                )
                return "PAPER_ENGINE_UNAVAILABLE"
            try:
                if _decimal(paper["capital"]) != current.simulation_capital.quantize(Decimal("0.01")):
                    raise PaperProfileError(
                        "SIMULATION_CAPITAL_MISMATCH",
                        "simulation capital must match the internal PAPER account",
                    )
                self._bind(current)
                return "BOUND"
            except PaperProfileError as error:
                self.last_activation_error = error.code
                self.store.save(
                    current.with_changes(
                        runtime_binding_state=BINDING_UNAVAILABLE,
                        runtime_binding_reason=error.code,
                        updated_at=_utc(self.clock()),
                    )
                )
                return error.code

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _load_strict(self):
        return self.store.load()

    def _require_revision(self, expected_revision: int) -> InternalPaperProfile:
        current = self._load_strict()
        if current is None:
            raise PaperProfileError("PROFILE_NOT_FOUND", "no saved profile exists")
        if type(expected_revision) is not int or expected_revision != current.profile_revision:
            raise PaperProfileRevisionConflict(current.profile_revision)
        return current

    @staticmethod
    def _account_version(profile: InternalPaperProfile) -> str:
        return f"{CHALLENGE}-r{profile.profile_revision}"

    def _account(self, profile: InternalPaperProfile) -> PaperPropAccount:
        if profile.simulation_capital is None:
            raise PaperProfileError("SIMULATION_CAPITAL_NOT_SET", "simulation capital is not set")
        daily = profile.daily_loss_limit if profile.daily_limit_enabled else None
        maximum = profile.maximum_loss_limit if profile.maximum_limit_enabled else None
        daily_limit = daily or maximum or Decimal("100")
        maximum_limit = maximum or daily or Decimal("100")
        return PaperPropAccount(
            account_id=ACCOUNT_ID,
            provider=PROVIDER,
            challenge=profile.challenge_reference or CHALLENGE,
            version=self._account_version(profile),
            phase=profile.phase,
            initial_balance=profile.simulation_capital,
            daily_limit=daily_limit,
            maximum_limit=maximum_limit,
            contract_status="VERIFIED",
            daily_method=profile.daily_loss_method,
            maximum_method=profile.maximum_loss_method,
            maximum_measurement_basis=MAXIMUM_METHODS[profile.maximum_loss_method]["measurementBasis"],
            reset_time=profile.daily_reset_time,
            reset_timezone=profile.timezone,
            other_loss_rules=False,
            stop_at_limit_allowed=True,
            internal_profile=True,
        )

    def _bands(self, profile: InternalPaperProfile, account: PaperPropAccount):
        protection = profile.protection_enabled
        daily_enabled = protection and profile.daily_limit_enabled
        maximum_enabled = protection and profile.maximum_limit_enabled
        per_trade_enabled = protection and profile.per_trade_limit_enabled
        daily = ProtectionBand(account.daily_limit, Decimal("0"), Decimal("0"), daily_enabled, False)
        maximum = ProtectionBand(account.maximum_limit, Decimal("0"), Decimal("0"), maximum_enabled, False)
        if per_trade_enabled and profile.max_loss_per_trade is not None:
            per_trade = ProtectionBand(profile.max_loss_per_trade, Decimal("0"), Decimal("0"), True, False)
        else:
            per_trade = ProtectionBand(Decimal("0"), Decimal("0"), Decimal("0"), False, False)
        return daily, maximum, per_trade

    def _bind(self, profile: InternalPaperProfile) -> None:
        engine = self._engine()
        account = self._account(profile)
        reader = PaperLossReader(
            engine,
            account,
            path=baseline_path(self.base_dir),
            clock=self.clock,
        )
        existing = self._service()
        if existing is not None:
            if getattr(existing.account, "version", None) == account.version and (
                profile.activated_revision == profile.profile_revision
            ):
                # Same revision already bound: reuse the service so judged
                # closes and stop periods are not re-created.
                service = existing
            else:
                self.detach()
                service = None
        else:
            service = None
        if service is None:
            try:
                outcome = bind_internal_paper_prop_runtime(
                    self.app,
                    engine,
                    account,
                    reader.read,
                    base_dir=self.base_dir,
                    authority=PROP_PAPER_AUTHORITY,
                )
            except ValueError as error:
                raise PaperProfileError(
                    "PAPER_ENGINE_BIND_REJECTED", str(error)
                ) from error
            if outcome not in ("BOUND", "ALREADY_BOUND"):
                raise PaperProfileError(
                    "PAPER_ENGINE_UNAVAILABLE",
                    "the internal PAPER engine could not be bound",
                )
            service = self._service()
        if service is None:
            raise PaperProfileError("PAPER_ENGINE_UNAVAILABLE", "the internal PAPER engine could not be bound")
        service.read_loss = reader.read
        service.clock = self.clock
        daily, maximum, per_trade = self._bands(profile, account)
        try:
            service.apply(
                account_id=account.account_id,
                contract_version=account.version,
                expected_revision=service.revision,
                daily=daily,
                maximum=maximum,
                exit_on_stop=False,
                per_trade=per_trade,
            )
        except ValueError as error:
            # Never leave a half-bound engine behind.
            self.detach()
            code = str(error)
            mapping = {
                "LOSS_CALCULATION_UNVERIFIED": "LOSS_AUTHORITY_UNVERIFIED",
                "PERSISTENCE_UNVERIFIED": "DEDUP_PERSISTENCE_UNVERIFIED",
                "REVISION_CONFLICT": "RUNTIME_REVISION_CONFLICT",
            }
            raise PaperProfileError(
                mapping.get(code, "PAPER_ENGINE_BIND_REJECTED"), code
            ) from error
        self.last_activation_error = None
        self.store.save(
            profile.with_changes(
                profile_status=STATUS_ACTIVE,
                activated_revision=profile.profile_revision,
                activation_generation=profile.activation_generation + 1,
                activation_timestamp=_utc(self.clock()),
                runtime_binding_state=BINDING_BOUND,
                runtime_binding_reason=None,
                updated_at=_utc(self.clock()),
            )
        )

    def detach(self) -> None:
        engine = self._engine()
        if engine is None:
            service = self._service()
            if service is not None:
                self.app.state.prop_paper_protection = None
            return
        bind_internal_paper_prop_runtime(
            self.app,
            engine,
            None,
            None,
            base_dir=self.base_dir,
            authority="NORMAL",
        )
