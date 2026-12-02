"""Запись брони и её истории выполняется в одной транзакции."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from accounts.verification import require_verified_client
from .models import Car, Maintenance, Rental, StatusLog
from .rules import check_booking
from .pricing import calculate_price


@transaction.atomic
def book(user, car_id, start, end):
    # BEGIN IMMEDIATE в SQLite выполняется до чтения машины и повторной проверки.
    car = Car.objects.get(pk=car_id)
    check_booking(user, car, start, end)
    quote = calculate_price(car.price_per_hour, start, end, car.price_per_day)
    rental = Rental.objects.create(
        user=user, car=car, start_time=start, end_time=end,
        hourly_rate=quote["hourly_rate"], daily_rate=quote["daily_rate"],
        billed_hours=quote["hours"], full_days=quote["full_days"],
        remaining_hours=quote["remaining_hours"], days_price=quote["days_price"],
        remainder_price=quote["remainder_price"], remainder_capped=quote["remainder_capped"],
        base_price=quote["base_price"], discount_percent=quote["discount_percent"],
        discount_amount=quote["discount_amount"], total_price=quote["total"],
        pricing_method=quote["pricing_method"],
    )
    StatusLog.objects.create(rental=rental, old_status="", new_status=rental.status, changed_by=user)
    return rental


def check_pickup(rental):
    require_verified_client(rental.user, rental.end_time)
    now = timezone.now()
    if rental.start_time > now:
        raise ValidationError("Время выдачи ещё не наступило.")
    if rental.end_time <= now:
        raise ValidationError("Период бронирования уже закончился. Выдача невозможна.")
    if not rental.car.is_enabled:
        raise ValidationError("Автомобиль отключён.")
    if rental.car.maintenance.filter(is_cancelled=False, start_time__lte=now, end_time__gt=now).exists():
        raise ValidationError("Сейчас автомобиль на ТО.")
    active = Rental.objects.filter(status=Rental.Status.ACTIVE)
    if active.filter(car=rental.car).exists():
        raise ValidationError("Автомобиль ещё не возвращён.")
    if active.filter(user=rental.user).exists():
        raise ValidationError("Сначала клиент должен вернуть предыдущий автомобиль.")


@transaction.atomic
def change_status(actor, rental_id, target):
    if not actor.is_active or not actor.is_staff or not actor.has_perm("rentals.change_rental"):
        raise PermissionDenied
    rental = Rental.objects.select_related("car").get(pk=rental_id)
    old = rental.status
    allowed = {
        Rental.Status.BOOKED: (Rental.Status.ACTIVE, Rental.Status.CANCELLED),
        Rental.Status.ACTIVE: (Rental.Status.COMPLETED,),
    }
    if target not in allowed.get(old, ()):
        raise ValidationError("Этот переход статуса запрещён.")
    if target == Rental.Status.ACTIVE:
        check_pickup(rental)
    rental.status = target
    rental.save(update_fields=["status"])
    StatusLog.objects.create(rental=rental, old_status=old, new_status=target, changed_by=actor)
    return rental


def fleet_with_state():
    # EXISTS возвращает признаки для каждой машины в одном запросе списка.
    now = timezone.now()
    leases = Rental.objects.filter(car_id=OuterRef("pk"))
    current_slot = {"start_time__lte": now, "end_time__gt": now}
    return Car.objects.annotate(
        issued=Exists(leases.filter(status=Rental.Status.ACTIVE)),
        late=Exists(leases.filter(status=Rental.Status.ACTIVE, end_time__lte=now)),
        in_service=Exists(Maintenance.objects.filter(car_id=OuterRef("pk"), is_cancelled=False, **current_slot)),
        waiting=Exists(leases.filter(status=Rental.Status.BOOKED, **current_slot)),
    )
