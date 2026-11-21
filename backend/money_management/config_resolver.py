"""Pure MM-2F configuration resolution."""
from dataclasses import replace

from .config_models import CONFIG_SCHEMA_VERSION, MoneyManagementConfigRoot
from .loss_models import LossLimitConfig
from .models import MoneyManagementConfig


# Canonical mapping between the persisted base configuration and the typed
# loss-limit configuration consumed by the loss decision engine. The persisted
# base configuration is the single authoritative source of truth; these helpers
# are the only supported conversion path so runtime and durable values cannot
# silently diverge.
LOSS_LIMIT_FIELDS = (
    ("daily_warning_pct", "daily_loss_warning_pct"),
    ("daily_block_pct", "daily_loss_block_pct"),
    ("weekly_warning_pct", "weekly_loss_warning_pct"),
    ("weekly_block_pct", "weekly_loss_block_pct"),
    ("monthly_warning_pct", "monthly_loss_warning_pct"),
    ("monthly_block_pct", "monthly_loss_block_pct"),
    ("maximum_drawdown_pct", "maximum_drawdown_pct"),
)


def loss_limit_config_from_money_management_config(base_config):
    """Derive the runtime loss-limit policy from the persisted base config."""
    if not isinstance(base_config, MoneyManagementConfig):
        raise TypeError("MoneyManagementConfig required")
    return LossLimitConfig(
        **{
            loss_field: getattr(base_config, base_field)
            for loss_field, base_field in LOSS_LIMIT_FIELDS
        }
    )


def apply_loss_limit_config_to_money_management_config(
    base_config, loss_limits
):
    """Return a base config whose persisted thresholds match ``loss_limits``."""
    if not isinstance(base_config, MoneyManagementConfig):
        raise TypeError("MoneyManagementConfig required")
    if not isinstance(loss_limits, LossLimitConfig):
        raise TypeError("LossLimitConfig required")
    return replace(
        base_config,
        **{
            base_field: getattr(loss_limits, loss_field)
            for loss_field, base_field in LOSS_LIMIT_FIELDS
        },
    )


def build_money_management_config_root(base_config, loss_limits=None):
    """Validate that persisted and runtime loss-limit policy agree."""
    if not isinstance(base_config, MoneyManagementConfig):
        raise TypeError("MoneyManagementConfig required")
    if loss_limits is None:
        loss_limits = loss_limit_config_from_money_management_config(base_config)
    return MoneyManagementConfigRoot(
        CONFIG_SCHEMA_VERSION, base_config, loss_limits
    )


def resolve_loss_limit_config(root_config: MoneyManagementConfigRoot) -> LossLimitConfig:
    if not isinstance(root_config, MoneyManagementConfigRoot):
        raise TypeError("root_config must be MoneyManagementConfigRoot")
    return root_config.loss_limits
