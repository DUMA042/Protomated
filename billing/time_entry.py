from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import uuid4

from .constants import TEN
from .errors import ValidationError
from .matter import Matter
from .role import Role
from .validators import _date_value, _description, _minutes, _role


@dataclass(frozen=True, eq=False)
class TimeEntry:
    worker: str
    role: Role
    matter: Matter
    work_date: date
    minutes: int
    description: str
    id: str = field(default_factory=lambda: uuid4().hex)

    # Validate and normalize entry fields.
    def __post_init__(self):
        if not isinstance(self.worker, str) or not self.worker.strip():
            raise ValidationError("Worker name is required")
        object.__setattr__(self, "worker", self.worker.strip())
        object.__setattr__(self, "role", _role(self.role))
        if not isinstance(self.matter, Matter):
            raise ValidationError("A time entry must belong to a matter")
        object.__setattr__(
            self, "work_date", _date_value(self.work_date, "Work date")
        )
        object.__setattr__(self, "minutes", _minutes(self.minutes))
        object.__setattr__(self, "description", _description(self.description))

    @property
    # Round minutes up to 6-minute blocks.
    def blocks(self):
        return (self.minutes + 5) // 6

    @property
    def hours(self):
        return Decimal(self.blocks) / TEN
