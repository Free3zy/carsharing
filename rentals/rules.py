"""Общие проверки для формы и для окончательного сохранения под блокировкой."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from .models import Maintenance, Rental

OCCUPYING = (Rental.Status.BOOKED, Rental.Status.ACTIVE)


def overlap(start, end):
    # Полуоткрытые интервалы разрешают две аренды встык.
    return Q(start_time__lt=end, end_time__gt=start)


def check_booking(user, car, start, end):
    now = timezone.now()
    if not user.is_authenticated:
        raise ValidationError("Для бронирования войдите в аккаунт.")
    if not car.is_enabled:
        raise ValidationError("Приём новых броней для автомобиля отключён.")
    if start < now:
        raise ValidationError("Начало аренды уже прошло.")
    if end <= start:
        raise ValidationError("Окончание должно быть позже начала.")
    if not timedelta(hours=1) <= end - start <= timedelta(days=7):
        raise ValidationError("Продолжительность аренды — от 1 часа до 7 суток.")
    if car.rentals.filter(status=Rental.Status.ACTIVE, end_time__lte=now).exists():
        raise ValidationError("Автомобиль не вернули вовремя. Бронирование откроется после возврата.")
    period = overlap(start, end)
    if car.rentals.filter(period, status__in=OCCUPYING).exists():
        raise ValidationError("На это время автомобиль уже забронирован или выдан.")
    if car.maintenance.filter(period, is_cancelled=False).exists():
        raise ValidationError("На выбранное время назначено техническое обслуживание.")
    if user.rentals.filter(period, status__in=OCCUPYING).exists():
        raise ValidationError("У вас уже есть аренда на это время.")


def check_maintenance(car, start, end, cancelled=False, pk=None):
    if end <= start:
        raise ValidationError("Окончание ТО должно быть позже начала.")
    if cancelled:
        return
    if car.maintenance.filter(overlap(start, end), is_cancelled=False).exclude(pk=pk).exists():
        raise ValidationError("Период пересекается с другим ТО.")
    overdue = Q(status=Rental.Status.ACTIVE, end_time__lte=timezone.now(), start_time__lt=end)
    scheduled = overlap(start, end) & Q(status__in=OCCUPYING)
    if car.rentals.filter(scheduled | overdue).exists():
        raise ValidationError("На этот период есть бронь или фактически выданный автомобиль.")
