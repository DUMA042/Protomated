from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .constants import CENT
from .errors import ValidationError
from .role import Role


def _as_decimal(value, name):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise ValidationError(
            f"{name} must be a Decimal or integer, got {type(value).__name__}"
        )
    number = value if isinstance(value, Decimal) else Decimal(value)
    if not number.is_finite():
        raise ValidationError(f"{name} must be a finite number")
    return number


def _money(value, name, *, positive=False):
    number = _as_decimal(value, name)
    try:
        if number != number.quantize(CENT):
            raise ValidationError(f"{name} must have at most 2 decimal places")
    except InvalidOperation as exc:
        raise ValidationError(f"{name} is out of range") from exc
    if positive and number <= 0:
        raise ValidationError(f"{name} must be greater than 0")
    if not positive and number < 0:
        raise ValidationError(f"{name} must not be negative")
    return number


def _percentage(value):
    number = _as_decimal(value, "Discount")
    if not 0 <= number <= 100:
        raise ValidationError("Discount must be between 0 and 100 percent")
    return number


def _minutes(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            f"Minutes must be a whole number, got {type(value).__name__}"
        )
    if value <= 0:
        raise ValidationError("Minutes must be greater than 0")
    return value


def _description(value):
    if not isinstance(value, str):
        raise ValidationError("Description is required")
    text = value.strip()
    if not text:
        raise ValidationError("Description is required")
    if len(text) > 200:
        raise ValidationError("Description must be at most 200 characters")
    return text


def _date_value(value, name):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValidationError(f"{name} must be a datetime.date")
    return value


def _role(value):
    if not isinstance(value, Role):
        raise ValidationError(f"Unknown role: {value!r}")
    return value
