"""Сутки плюс остаток часов. Этот модуль не создаёт бронирований."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError

MIN_RENTAL_DURATION = timedelta(hours=1)
MAX_RENTAL_DURATION = timedelta(days=14)
CENT = Decimal("0.01")

PRICING_METHOD = "hybrid_v1"


def check_duration(start, end):
    if end <= start:
        raise ValidationError("Окончание должно быть позже начала.")
    if not MIN_RENTAL_DURATION <= end - start <= MAX_RENTAL_DURATION:
        raise ValidationError("Продолжительность аренды — от 1 часа до 14 суток.")


def _rate(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result <= 0:
            raise ValueError
        if result != result.quantize(CENT):
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Тариф должен быть положительной суммой с точностью до копеек.")
    return result.quantize(CENT)


def effective_daily_rate(hourly_rate, daily_rate=None):
    hourly = _rate(hourly_rate)
    # Переходный режим для машин без настроенного суточного тарифа.
    return _rate(daily_rate) if daily_rate is not None else hourly * 24


def duration_label(duration):
    seconds = int(duration.total_seconds())
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = []
    for value, unit in ((days, "сут."), (hours, "ч"), (minutes, "мин"), (seconds, "с")):
        if value:
            parts.append(f"{value} {unit}")
    return " ".join(parts) or "0 с"


def calculate_price(hourly_rate, start, end, daily_rate=None):
    """Оба тарифа передаются сервером; скидка зависит от точного периода."""
    check_duration(start, end)
    hourly = _rate(hourly_rate)
    daily = effective_daily_rate(hourly, daily_rate)
    duration = end - start
    full_days, remainder = divmod(duration, timedelta(days=1))
    hours, fraction = divmod(remainder, timedelta(hours=1))
    remaining_hours = hours + int(bool(fraction))
    billed_hours, total_fraction = divmod(duration, timedelta(hours=1))
    billed_hours += int(bool(total_fraction))

    days_price = (daily * full_days).quantize(CENT)
    hourly_remainder = (hourly * remaining_hours).quantize(CENT)
    remainder_price = min(hourly_remainder, daily) if remainder else Decimal("0.00")
    remainder_capped = bool(remainder) and hourly_remainder > daily
    base_price = days_price + remainder_price

    percent = Decimal("0.00")
    for days, discount in ((11, "15.00"), (7, "10.00"), (4, "7.00"), (2, "3.00")):
        if duration >= timedelta(days=days):
            percent = Decimal(discount)
            break
    discount_amount = (base_price * percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)

    return {
        "pricing_method": PRICING_METHOD,
        "duration_label": duration_label(duration),
        "hourly_rate": hourly,
        "daily_rate": daily,
        "daily_rate_fallback": daily_rate is None,
        "full_days": full_days,
        "remaining_hours": remaining_hours,
        "hours": billed_hours,
        "days_price": days_price,
        "hourly_remainder": hourly_remainder,
        "remainder_price": remainder_price,
        "remainder_capped": remainder_capped,
        "base_price": base_price,
        "discount_percent": percent,
        "discount_amount": discount_amount,
        "total": base_price - discount_amount,
    }
