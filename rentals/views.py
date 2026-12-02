from accounts.verification import require_verified_client
from django.urls import reverse
from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .customer_forms import CarPeriodForm, ContactRequestForm
from .forms import BookingForm
from .models import Car, Maintenance, Rental
from .rules import OCCUPYING, check_booking, overlap
from .search_forms import FleetSearchForm
from .services import book, fleet_with_state
from .pricing import calculate_price, effective_daily_rate


def fleet(request):
    keys = ("start", "end", "car_class", "brand")
    searched = any(request.GET.get(key) for key in keys)
    form = FleetSearchForm(request.GET if searched else None)

    cars = fleet_with_state()
    period_selected = False
    booking_query = ""
    notice = ""

    if searched:
        if not form.is_valid():
            cars = cars.none()
        else:
            data = form.cleaned_data

            if data["car_class"]:
                cars = cars.filter(car_class=data["car_class"])

            if data["brand"]:
                cars = cars.filter(brand=data["brand"])

            start = data["start"]
            end = data["end"]

            if start and end:
                period_selected = True

                busy_rentals = Rental.objects.filter(
                    overlap(start, end),
                    car_id=OuterRef("pk"),
                    status__in=OCCUPYING,
                )
                busy_maintenance = Maintenance.objects.filter(
                    overlap(start, end),
                    car_id=OuterRef("pk"),
                    is_cancelled=False,
                )

                cars = cars.annotate(
                    busy_rental=Exists(busy_rentals),
                    busy_maintenance=Exists(busy_maintenance),
                ).filter(
                    is_enabled=True,
                    late=False,
                    busy_rental=False,
                    busy_maintenance=False,
                )

                if request.user.is_authenticated:
                    user_has_overlap = Rental.objects.filter(
                        overlap(start, end),
                        user=request.user,
                        status__in=OCCUPYING,
                    ).exists()

                    if user_has_overlap:
                        notice = (
                            "У вас уже есть аренда на это время. "
                            "Выберите другой период."
                        )
                        cars = cars.none()

                booking_query = urlencode({
                    "start": timezone.localtime(start).strftime(
                        "%Y-%m-%dT%H:%M"
                    ),
                    "end": timezone.localtime(end).strftime(
                        "%Y-%m-%dT%H:%M"
                    ),
                })

    return render(
        request,
        "rentals/fleet.html",
        {
            "cars": cars,
            "search_form": form,
            "searched": searched,
            "period_selected": period_selected,
            "booking_query": booking_query,
            "search_notice": notice,
            "fleet_page": True,
        },
    )


def check_public_availability(user, car, start, end):
    """Предварительная проверка; она не создаёт и не резервирует бронь."""

    if user.is_authenticated:
        check_booking(user, car, start, end, verify_client=False)
        return

    if not car.is_enabled:
        raise ValidationError(
            "Приём новых броней для автомобиля отключён."
        )

    if car.rentals.filter(
        status=Rental.Status.ACTIVE,
        end_time__lte=timezone.now(),
    ).exists():
        raise ValidationError(
            "Автомобиль не вернули вовремя. "
            "Бронирование откроется после возврата."
        )

    if car.rentals.filter(
        overlap(start, end),
        status__in=OCCUPYING,
    ).exists():
        raise ValidationError(
            "На выбранное время автомобиль уже занят."
        )

    if car.maintenance.filter(
        overlap(start, end),
        is_cancelled=False,
    ).exists():
        raise ValidationError(
            "На выбранное время назначено техническое обслуживание."
        )


@require_http_methods(["GET"])
def car_detail(request, car_id):
    # Публичная страница: авторизация здесь не требуется.
    car = get_object_or_404(
        Car.objects.prefetch_related("photos"),
        pk=car_id,
    )

    gallery = []

    if car.image:
        gallery.append({
            "url": car.image.url,
            "caption": f"{car.brand} {car.model}",
        })
    elif car.image_url:
        gallery.append({
            "url": car.image_url,
            "caption": f"{car.brand} {car.model}",
        })

    for photo in car.photos.all():
        gallery.append({
            "url": photo.image.url,
            "caption": photo.caption or f"{car.brand} {car.model}",
        })

    default_start = (
        timezone.localtime() + timedelta(hours=1)
    ).replace(minute=0, second=0, microsecond=0)

    has_dates = bool(
        request.GET.get("start") or request.GET.get("end")
    )

    period_form = CarPeriodForm(
        request.GET if has_dates else None,
        initial={
            "start": default_start,
            "end": default_start + timedelta(hours=1),
        },
    )

    quote = None

    if has_dates and period_form.is_valid():
        start = period_form.cleaned_data["start"]
        end = period_form.cleaned_data["end"]

        try:
            check_public_availability(
                request.user, car, start, end
            )
        except ValidationError as error:
            period_form.add_error(None, error)
        else:
            quote = calculate_price(car.price_per_hour, start, end, car.price_per_day)

    return render(
        request,
        "rentals/car_detail.html",
        {
            "car": car,
            "gallery": gallery,
            "period_form": period_form,
            "quote": quote,
            "effective_daily_rate": effective_daily_rate(car.price_per_hour, car.price_per_day),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def book_car(request, car_id):
    car = get_object_or_404(Car, pk=car_id)
    try:
        require_verified_client(request.user)
    except ValidationError as error:
        messages.info(request, " ".join(error.messages))
        next_url = request.get_full_path()
        if request.method == "POST":
            dates = {"start": request.POST.get("start_time", ""), "end": request.POST.get("end_time", "")}
            next_url = reverse("rentals:book", args=[car.pk]) + "?" + urlencode(dates)
        return redirect(reverse("accounts:profile") + "?" + urlencode({"next": next_url}))

    start = (
        timezone.localtime() + timedelta(hours=1)
    ).replace(minute=0, second=0, microsecond=0)

    initial = {
        "start_time": start,
        "end_time": start + timedelta(hours=1),
    }
    date_errors = []

    if request.method == "GET" and (
        request.GET.get("start") or request.GET.get("end")
    ):
        selected = CarPeriodForm({
            "start": request.GET.get("start", ""),
            "end": request.GET.get("end", ""),
        })

        if selected.is_valid():
            initial = {
                "start_time": selected.cleaned_data["start"],
                "end_time": selected.cleaned_data["end"],
            }
        else:
            date_errors = [
                error
                for errors in selected.errors.values()
                for error in errors
            ]

    form = BookingForm(
        request.POST if request.method == "POST" else None,
        user=request.user,
        car=car,
        initial=initial,
    )

    quote = None
    if request.method == "POST":
        valid = form.is_valid()
        quote_start = form.cleaned_data.get("start_time")
        quote_end = form.cleaned_data.get("end_time")
        if quote_start and quote_end:
            try:
                quote = calculate_price(car.price_per_hour, quote_start, quote_end, car.price_per_day)
            except ValidationError:
                quote = None
        if valid and request.POST.get("action") != "preview":
            try:
                rental = book(request.user, car.pk, form.cleaned_data["start_time"], form.cleaned_data["end_time"])
            except ValidationError as error:
                form.add_error(None, error)
            except Car.DoesNotExist:
                form.add_error(None, "Автомобиль больше не входит в автопарк.")
            else:
                messages.success(request, f"Бронь №{rental.pk} создана.")
                return redirect("rentals:detail", pk=rental.pk)
    elif not date_errors:
        quote = calculate_price(car.price_per_hour, initial["start_time"], initial["end_time"], car.price_per_day)

    return render(
        request,
        "rentals/book.html",
        {
            "form": form,
            "car": car,
            "date_errors": date_errors,
            "quote": quote,
            "effective_daily_rate": effective_daily_rate(car.price_per_hour, car.price_per_day),
        },
    )


@require_http_methods(["GET", "POST"])
def contact_request(request):
    form = ContactRequestForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST" and form.is_valid():
        now = timezone.now().timestamp()
        last_sent = request.session.get("last_contact_request", 0)

        # Ограничение случайных повторных отправок в одной сессии.
        if now - last_sent < 60:
            form.add_error(
                None,
                "Вы недавно отправили заявку. "
                "Повторить отправку можно через минуту.",
            )
        else:
            form.save()
            request.session["last_contact_request"] = now
            return redirect("rentals:contact_success")

    return render(
        request,
        "rentals/contact_request.html",
        {"form": form},
    )


@require_http_methods(["GET"])
def contact_success(request):
    return render(request, "rentals/contact_success.html")


@login_required
def my_rentals(request):
    from django.core.paginator import Paginator
    rows = Rental.objects.filter(user=request.user).select_related("car")
    counts = {"total": rows.count(), "active": rows.filter(status="active").count(),
              "booked": rows.filter(status="booked").count()}
    status = request.GET.get("status", "")
    if status in Rental.Status.values:
        rows = rows.filter(status=status)
    else:
        status = ""
    page = Paginator(rows, 10).get_page(request.GET.get("page"))
    return render(request, "rentals/list.html", {
        "rentals": page.object_list, "page_obj": page, "counts": counts,
        "status": status, "statuses": Rental.Status.choices,
    })


@login_required
def detail(request, pk):
    rental = get_object_or_404(
        Rental.objects.select_related("car").prefetch_related("logs"),
        pk=pk,
        user=request.user,
    )
    return render(
        request,
        "rentals/detail.html",
        {"rental": rental},
    )