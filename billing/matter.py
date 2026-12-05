from types import MappingProxyType

from .errors import ValidationError
from .matter_kind import MatterKind
from .rates import DEFAULT_RATES
from .validators import _money, _role


class Matter:
    # Validate matter kind, name, fee, and overrides.
    def __init__(self, kind, name, *, flat_fee=None, rate_overrides=None):
        if not isinstance(kind, MatterKind):
            raise ValidationError(f"Unknown matter kind: {kind!r}")
        if not isinstance(name, str) or not name.strip():
            raise ValidationError("A matter name is required")
        self._kind, self.name = kind, name.strip()
        if kind is MatterKind.FLAT_FEE:
            if flat_fee is None:
                raise ValidationError("A flat-fee matter requires a flat fee")
            self._flat_fee = _money(flat_fee, "Flat fee", positive=True)
        else:
            if flat_fee is not None:
                raise ValidationError("An hourly matter must not have a flat fee")
            self._flat_fee = None
        self._overrides = {}
        for role, rate in (rate_overrides or {}).items():
            self.set_rate_override(role, rate)

    @property
    def kind(self):
        return self._kind

    @property
    def flat_fee(self):
        return self._flat_fee

    @property
    def overrides(self):
        return MappingProxyType(self._overrides)

    def set_rate_override(self, role, rate):
        role = _role(role)
        self._overrides[role] = _money(
            rate, f"Rate override for {role.value}", positive=True
        )

    # Use the override or fall back to the default rate.
    def rate_for(self, role):
        role = _role(role)
        return self._overrides.get(role, DEFAULT_RATES[role])
