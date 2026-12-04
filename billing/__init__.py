"""Public API for the Harbor & Finch time-and-billing module."""

from .billed_line import BilledLine
from .constants import CENT, D0, HUNDRED, TEN
from .discard_preview import DiscardPreview
from .discard_token import DiscardToken
from .errors import (
    BillingError,
    BillingRuleError,
    DiscardConfirmationRequired,
    FlatFeeAlreadyInvoiced,
    ImmutableInvoiceError,
    InvalidDiscardState,
    StaleDiscardPreview,
    UnknownDiscardToken,
    ValidationError,
)
from .invoice import Invoice
from .invoice_status import InvoiceStatus
from .matter import Matter
from .matter_kind import MatterKind
from .rates import DEFAULT_RATES
from .registry import BillingRegistry
from .role import Role
from .time_entry import TimeEntry

__all__ = [
    "BilledLine",
    "BillingError",
    "BillingRegistry",
    "BillingRuleError",
    "CENT",
    "DEFAULT_RATES",
    "D0",
    "DiscardConfirmationRequired",
    "DiscardPreview",
    "DiscardToken",
    "FlatFeeAlreadyInvoiced",
    "HUNDRED",
    "ImmutableInvoiceError",
    "InvalidDiscardState",
    "Invoice",
    "InvoiceStatus",
    "Matter",
    "MatterKind",
    "Role",
    "StaleDiscardPreview",
    "TEN",
    "TimeEntry",
    "UnknownDiscardToken",
    "ValidationError",
]
