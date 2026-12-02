from functools import wraps
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from rentals.access import is_employee
from .models import ClientProfile, ClientReviewLog
from .verification_forms import ClientProfileForm, ClientDecisionForm


def check_staff(*permissions):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_active or not (request.user.is_superuser or is_employee(request.user)):
                raise PermissionDenied
            if not request.user.has_perms(["accounts." + name for name in permissions]):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


def safe_next(request):
    value = request.POST.get("next", "") if request.method == "POST" else request.GET.get("next", "")
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return value
    return ""


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def profile(request):
    item, _ = ClientProfile.objects.get_or_create(user=request.user)
    next_url = safe_next(request)
    old_data = {name: getattr(item, name) for name in ("full_name", "phone", "email")}
    old_files = {name: getattr(item, name).name for name in ("document_front", "passport_image")}
    form = ClientProfileForm(request.POST if request.method == "POST" else None,
                             request.FILES if request.method == "POST" else None, instance=item)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["revision"] != item.revision:
            form.add_error(None, "Данные уже изменились. Обновите страницу и повторите отправку.")
        elif item.status in ("pending", "approved") and not request.FILES and all(form.cleaned_data.get(name) == value for name, value in old_data.items()):
            messages.info(request, "Изменений нет. Текущее состояние проверки сохранено.")
            return redirect(reverse("accounts:profile") + ("?" + urlencode({"next": next_url}) if next_url else ""))
        else:
            item = form.save(commit=False)
            if "document_front" in request.FILES:
                item.license_number = ""
                item.license_issued = None
                item.license_expires = None
            item.status = ClientProfile.Status.PENDING
            item.revision += 1
            item.review_comment = ""
            item.reviewed_by = None
            item.reviewed_at = None
            item.submitted_at = timezone.now()
            item.save()
            ClientReviewLog.objects.create(profile=item, actor=request.user, revision=item.revision, status=item.status)
            for name, previous in old_files.items():
                field = getattr(item, name)
                if previous and previous != field.name:
                    transaction.on_commit(lambda storage=field.storage, path=previous: storage.delete(path))
            messages.success(request, "Данные отправлены сотруднику. После подтверждения можно бронировать.")
            return redirect(reverse("accounts:profile") + ("?" + urlencode({"next": next_url}) if next_url else ""))
    return render(request, "accounts/profile.html", {"profile": item, "form": form, "next": next_url})


@check_staff("view_clientprofile")
@never_cache
@require_GET
def checks(request):
    rows = ClientProfile.objects.exclude(status="draft").select_related("user")
    status = request.GET.get("status", "pending")
    if status in ClientProfile.Status.values:
        rows = rows.filter(status=status)
    else:
        status = ""
    return render(request, "accounts/staff/client_checks.html", {
        "page_obj": Paginator(rows, 10).get_page(request.GET.get("page")),
        "statuses": ClientProfile.Status.choices, "status": status, "section": "clients",
    })


@check_staff("view_clientprofile", "change_clientprofile")
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def review(request, pk):
    item = get_object_or_404(ClientProfile.objects.select_related("user", "reviewed_by"), pk=pk)
    form = ClientDecisionForm(request.POST if request.method == "POST" else None, initial={"revision": item.revision})
    if request.method == "POST" and form.is_valid():
        if item.user_id == request.user.pk:
            form.add_error(None, "Нельзя подтверждать собственные документы.")
        elif (item.status != ClientProfile.Status.PENDING and not (
            item.status == ClientProfile.Status.APPROVED and form.cleaned_data["decision"] == "rejected"
        )) or item.revision != form.cleaned_data["revision"]:
            form.add_error(None, "Данные или решение уже изменились. Обновите страницу.")
        elif form.cleaned_data["decision"] == "approved" and not (
            item.full_name and item.phone and item.email
            and item.document_front and item.passport_image
            and item.document_front.storage.exists(item.document_front.name)
            and item.passport_image.storage.exists(item.passport_image.name)
        ):
            form.add_error(None, "Данные неполные или отсутствует один из документов.")
        else:
            item.status = form.cleaned_data["decision"]
            item.review_comment = form.cleaned_data["comment"].strip()
            item.reviewed_by = request.user
            item.reviewed_at = timezone.now()
            item.revision += 1
            item.save(update_fields=["status", "review_comment", "reviewed_by", "reviewed_at", "revision", "updated_at"])
            ClientReviewLog.objects.create(profile=item, actor=request.user, revision=item.revision, status=item.status, comment=item.review_comment)
            messages.success(request, "Решение сохранено.")
            return redirect("accounts:client_review", pk=item.pk)
    return render(request, "accounts/staff/client_review.html", {"profile": item, "form": form, "section": "clients"})


@login_required
@never_cache
@require_GET
def document(request, pk, side):
    item = get_object_or_404(ClientProfile, pk=pk)
    can_review = (request.user.is_superuser or is_employee(request.user)) and request.user.has_perm("accounts.view_clientprofile")
    if item.user_id != request.user.pk and not can_review:
        raise PermissionDenied
    fields = {"front": "document_front", "back": "document_back", "passport": "passport_image"}
    if side not in fields:
        raise Http404
    field = getattr(item, fields[side])
    if not field:
        raise Http404("Файл не найден")
    try:
        stream = field.open("rb")
    except OSError:
        raise Http404("Файл не найден")
    response = FileResponse(stream, as_attachment=True, filename=("passport" if side == "passport" else "license-" + side) + "." + field.name.rsplit(".", 1)[-1], content_type="application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    add_never_cache_headers(response)
    return response
