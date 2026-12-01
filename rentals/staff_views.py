"""Рабочий кабинет. Запись статусов аренды проходит через общий сервис."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .access import operator_required
from .models import ContactRequest, Maintenance, Rental
from .services import change_status
from .staff_forms import StaffMaintenanceForm


def paginate(request, rows):
    return Paginator(rows, 10).get_page(request.GET.get("page"))


@operator_required("view_rental", "view_contactrequest", "view_maintenance")
@require_GET
def dashboard(request):
    today = timezone.localdate()
    rentals = Rental.objects.select_related("car", "user")
    stats = {
        "pickups": rentals.filter(status="booked", start_time__date=today).count(),
        "returns": rentals.filter(status="active", end_time__date=today).count(),
        "overdue": rentals.filter(status="active", end_time__lte=timezone.now()).count(),
        "requests": ContactRequest.objects.filter(status="new").count(),
    }
    upcoming = rentals.filter(Q(status="active") | Q(status="booked", start_time__date=today)).order_by("start_time", "pk")[:8]
    return render(request, "rentals/staff/dashboard.html", {"stats": stats, "rentals": upcoming, "section": "overview"})


@operator_required("view_rental")
@require_GET
def rentals(request):
    rows = Rental.objects.select_related("car", "user")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    today = request.GET.get("today", "")
    if today == "pickup":
        rows = rows.filter(status="booked", start_time__date=timezone.localdate())
    elif today == "return":
        rows = rows.filter(status="active", end_time__date=timezone.localdate())
    else:
        today = ""
    if status == "overdue":
        rows = rows.filter(status="active", end_time__lte=timezone.now())
    elif status in Rental.Status.values:
        rows = rows.filter(status=status)
    else:
        status = ""
    if q:
        search = Q(car__brand__icontains=q) | Q(car__model__icontains=q) | Q(car__license_plate__icontains=q) | Q(user__username__icontains=q)
        if q.isdecimal():
            search |= Q(pk=int(q))
        rows = rows.filter(search)
    return render(request, "rentals/staff/rentals.html", {
        "page_obj": paginate(request, rows), "status": status, "q": q,
        "statuses": Rental.Status.choices, "section": "rentals", "today": today,
    })


@operator_required("view_rental", "view_statuslog")
@require_GET
def rental_detail(request, pk):
    rental = get_object_or_404(Rental.objects.select_related("car", "user").prefetch_related("logs"), pk=pk)
    return render(request, "rentals/detail.html", {"rental": rental, "staff_mode": True})


@operator_required("view_rental", "change_rental")
@require_POST
def rental_action(request, pk):
    get_object_or_404(Rental, pk=pk)
    targets = {"issue": Rental.Status.ACTIVE, "receive": Rental.Status.COMPLETED, "cancel": Rental.Status.CANCELLED}
    target = targets.get(request.POST.get("action"))
    if target is None:
        messages.error(request, "Неизвестное действие.")
    else:
        try:
            change_status(request.user, pk, target)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Статус аренды обновлён.")
    return redirect("rentals:staff_rental_detail", pk=pk)


@operator_required("view_contactrequest")
@require_GET
def contacts(request):
    status = request.GET.get("status", "")
    rows = ContactRequest.objects.all()
    if status in ContactRequest.Status.values:
        rows = rows.filter(status=status)
    else:
        status = ""
    return render(request, "rentals/staff/contacts.html", {
        "page_obj": paginate(request, rows), "status": status,
        "statuses": ContactRequest.Status.choices, "section": "contacts",
    })


@operator_required("view_contactrequest", "change_contactrequest")
@require_POST
@transaction.atomic
def contact_action(request, pk):
    item = get_object_or_404(ContactRequest, pk=pk)
    status = request.POST.get("status")
    if status not in ContactRequest.Status.values:
        messages.error(request, "Недопустимый статус заявки.")
    elif request.POST.get("previous_status") != item.status:
        messages.warning(request, "Заявку уже изменили. Обновите страницу.")
    else:
        item.status = status
        item.save(update_fields=["status"])
        messages.success(request, "Статус заявки обновлён.")
    return redirect("rentals:staff_contacts")


@operator_required("view_maintenance")
@require_GET
def maintenance(request):
    status = request.GET.get("status", "")
    rows = Maintenance.objects.select_related("car")
    if status == "planned":
        rows = rows.filter(is_cancelled=False, end_time__gt=timezone.now())
    elif status == "cancelled":
        rows = rows.filter(is_cancelled=True)
    else:
        status = ""
    return render(request, "rentals/staff/maintenance.html", {
        "page_obj": paginate(request, rows), "status": status, "section": "maintenance",
    })


@operator_required("view_maintenance", "add_maintenance")
@require_http_methods(["GET", "POST"])
@transaction.atomic
def maintenance_add(request):
    # Транзакция охватывает проверку интервалов и сохранение, как в Django Admin.
    form = StaffMaintenanceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Техническое обслуживание назначено.")
        return redirect("rentals:staff_maintenance")
    return render(request, "rentals/staff/maintenance_form.html", {"form": form, "section": "maintenance"})


@operator_required("view_maintenance", "change_maintenance")
@require_POST
@transaction.atomic
def maintenance_cancel(request, pk):
    item = get_object_or_404(Maintenance, pk=pk)
    if not item.is_cancelled:
        item.is_cancelled = True
        item.save(update_fields=["is_cancelled"])
        messages.success(request, "ТО отменено. Доступность машины будет проверяться при бронировании.")
    else:
        messages.info(request, "Это ТО уже отменено.")
    return redirect("rentals:staff_maintenance")
