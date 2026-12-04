from decimal import Decimal

from .role import Role

DEFAULT_RATES = {
    Role.PARTNER: Decimal("400"),
    Role.ASSOCIATE: Decimal("250"),
    Role.PARALEGAL: Decimal("120"),
}
