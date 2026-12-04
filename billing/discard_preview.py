from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .discard_token import DiscardToken

if TYPE_CHECKING:
    from .invoice import Invoice
    from .time_entry import TimeEntry


@dataclass(frozen=True)
class DiscardPreview:
    token: DiscardToken
    invoice: Invoice
    entries: tuple[TimeEntry, ...]

    @property
    def entry_count(self):
        return len(self.entries)

    @property
    def requires_confirmation(self):
        return bool(self.entries)
