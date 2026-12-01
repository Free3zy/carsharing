"""Публичная занятость без данных клиентов и описаний ТО."""

import calendar
import re
from datetime import date, datetime, time, timedelta

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Car, Rental
from .rules import OCCUPYING, overlap


@require_GET
@never_cache
def car_availability(request, car_id):
    car = get_object_or_404(Car, pk=car_id)

    today = timezone.localdate()
    value = request.GET.get("month", today.strftime("%Y-%m"))

    if not re.fullmatch(r"\d{4}-\d{2}", value):
        return JsonResponse(
            {"error": "Месяц указывается в формате ГГГГ-ММ."},
            status=400,
        )

    try:
        first = date.fromisoformat(value + "-01")
    except ValueError:
        return JsonResponse(
            {"error": "Некорректный месяц."},
            status=400,
        )

    distance = (
        (first.year - today.year) * 12
        + first.month
        - today.month
    )

    if not 0 <= distance <= 12:
        return JsonResponse(
            {
                "error": (
                    "Доступен текущий месяц "
                    "и следующие 12 месяцев."
                )
            },
            status=400,
        )

    tz = timezone.get_current_timezone()
    month_days = calendar.monthrange(
        first.year,
        first.month,
    )[1]

    start = datetime.combine(first, time.min, tzinfo=tz)
    end = start + timedelta(days=month_days)

    intervals = []

    for rental in car.rentals.filter(
        overlap(start, end),
        status__in=OCCUPYING,
    ):
        intervals.append(
            (
                rental.start_time,
                rental.end_time,
                "rental",
            )
        )

    for maintenance in car.maintenance.filter(
        overlap(start, end),
        is_cancelled=False,
    ):
        intervals.append(
            (
                maintenance.start_time,
                maintenance.end_time,
                "maintenance",
            )
        )

    intervals.sort(key=lambda row: row[0])

    overdue = car.rentals.filter(
        status=Rental.Status.ACTIVE,
        end_time__lte=timezone.now(),
    ).exists()

    blocked = ""

    if not car.is_enabled:
        blocked = "Приём новых броней отключён."
    elif overdue:
        blocked = (
            "Доступность уточняется "
            "после возврата автомобиля."
        )

    days = []

    for index in range(month_days):
        day_start = start + timedelta(days=index)
        day_end = day_start + timedelta(days=1)

        slots = [
            {
                "start": timezone.localtime(
                    max(interval_start, day_start)
                ).isoformat(),
                "end": timezone.localtime(
                    min(interval_end, day_end)
                ).isoformat(),
                "kind": kind,
            }
            for interval_start, interval_end, kind in intervals
            if interval_start < day_end
            and interval_end > day_start
        ]

        # Проверяем, покрывают ли интервалы весь день.
        # Два интервала встык считаются непрерывной занятостью.
        cursor = day_start

        for interval_start, interval_end, _ in intervals:
            if interval_start >= day_end:
                continue

            if interval_end <= day_start:
                continue

            if interval_start > cursor:
                break

            cursor = max(cursor, interval_end)

        if cursor >= day_end:
            state = "busy"
        elif slots:
            state = "partial"
        else:
            state = "free"

        if blocked:
            state = "blocked"

        days.append(
            {
                "date": day_start.date().isoformat(),
                "state": state,
                "slots": slots,
            }
        )

    offset = start.strftime("%z")
    offset = offset[:3] + ":" + offset[3:]

    return JsonResponse(
        {
            "month": value,
            "today": today.isoformat(),
            "timezone": str(tz),
            "offset": offset,
            "blocked": blocked,
            "days": days,
        }
    )