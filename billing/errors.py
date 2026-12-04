class BillingError(Exception):
    """Base class for all billing errors."""


class ValidationError(BillingError, ValueError):
    """Bad input was rejected."""


class ImmutableInvoiceError(BillingError):
    """A finalized or voided invoice was asked to change."""


class BillingRuleError(BillingError):
    """A billing rule forbids the requested operation."""


class FlatFeeAlreadyInvoiced(BillingRuleError):
    """A flat-fee matter already has a finalized invoice."""


class DiscardConfirmationRequired(BillingError):
    """A draft with entries must be previewed and confirmed before discard."""


class InvalidDiscardState(BillingError):
    """Only drafts can be discarded."""


class UnknownDiscardToken(BillingError):
    """The discard token is unknown or was already used."""


class StaleDiscardPreview(BillingError):
    """The draft changed after the discard was previewed."""
