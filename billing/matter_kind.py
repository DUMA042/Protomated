from enum import Enum


class MatterKind(str, Enum):
    HOURLY = "hourly"
    FLAT_FEE = "flat_fee"
