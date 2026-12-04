from enum import Enum


class InvoiceStatus(str, Enum):
    DRAFT = "draft"
    FINALIZED = "finalized"
    VOIDED = "voided"
    DISCARDED = "discarded"
