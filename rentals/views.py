from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .forms import BookingForm
from .models import Car, Rental
from .services import book, fleet_with_state


def fleet(request):
    return render(request, "rentals/fleet.html", {"cars": fleet_with_state()})


@login_required
@require_http_methods(["GET", "POST"])
def book_car(request, car_id):
    car = get_object_or_404(Car, pk=car_id)
    start = (timezone.localtime() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    form = BookingForm(request.POST if request.method == "POST" else None, user=request.user, car=car,
                       initial={"start_time": start, "end_time": start + timedelta(hours=1)})
    if request.method == "POST" and form.is_valid():
        try:
            rental = book(request.user, car.pk, form.cleaned_data["start_time"], form.cleaned_data["end_time"])
        except ValidationError as error:
            # Между показом формы и записью интервал мог занять другой клиент.
            form.add_error(None, error)
        except Car.DoesNotExist:
            form.add_error(None, "Автомобиль больше не входит в автопарк.")
        else:
            messages.success(request, "Бронь создана.")
            return redirect("rentals:detail", pk=rental.pk)
    return render(request, "rentals/book.html", {"form": form, "car": car})


@login_required
def my_rentals(request):
    rows = Rental.objects.filter(user=request.user).select_related("car")
    return render(request, "rentals/list.html", {"rentals": rows})


@login_required
def detail(request, pk):
    rental = get_object_or_404(Rental.objects.select_related("car"), pk=pk, user=request.user)
    return render(request, "rentals/detail.html", {"rental": rental})
