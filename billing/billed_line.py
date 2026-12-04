from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .constants import TEN
from .role import Role


@dataclass(frozen=True)
class BilledLine:
    entry_id: str
    worker: str
    role: Role
    work_date: date
    minutes: int
    blocks: int
    description: str
    rate: Decimal | None
    amount: Decimal | None

    @property
    def hours(self):
        return Decimal(self.blocks) / TEN
