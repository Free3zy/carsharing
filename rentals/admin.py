from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils.html import format_html

from .forms import MaintenanceForm
from .models import (
    Car,
    CarPhoto,
    ContactRequest,
    Maintenance,
    Rental,
    StatusLog,
)
from .services import change_status


admin.site.site_header = "Панель администратора Каршеринга"
admin.site.site_title = "Панель администратора Каршеринга"
admin.site.index_title = "Управление сервисом"


class CarPhotoInline(admin.TabularInline):
    model = CarPhoto
    extra = 1
    fields = ("image", "caption", "position")


@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    list_display = (
        "brand",
        "model",
        "license_plate",
        "car_class",
        "price_per_hour",
        "price_per_day",
        "is_enabled",
    )
    list_filter = ("is_enabled", "car_class", "brand")
    search_fields = ("brand", "model", "license_plate")
    readonly_fields = ("photo_preview",)
    inlines = [CarPhotoInline]
    actions = ["disable"]

    fieldsets = (
        (
            "Основное",
            {
                "fields": (
                    "brand",
                    "model",
                    "license_plate",
                    "car_class",
                    "price_per_hour",
                    "price_per_day",
                    "is_enabled",
                )
            },
        ),
        (
            "Фотография",
            {
                "fields": (
                    "image",
                    "image_url",
                    "photo_preview",
                )
            },
        ),
        (
            "Характеристики",
            {
                "fields": (
                    "transmission",
                    "seats",
                    "drive_type",
                    "fuel_type",
                    "air_conditioning",
                    "description",
                )
            },
        ),
    )

    @admin.display(description="Предпросмотр фотографии")
    def photo_preview(self, obj):
        if not obj:
            return "Фотография не указана."

        if obj.image:
            url = obj.image.url
        elif obj.image_url:
            url = obj.image_url
        else:
            return "Фотография не указана."

        return format_html(
            '<img src="{}" alt="{}" '
            'referrerpolicy="no-referrer" '
            'style="max-width:320px;max-height:200px;'
            'object-fit:contain;border-radius:8px;">',
            url,
            f"{obj.brand} {obj.model}",
        )

    @admin.action(
        description="Отключить новые брони",
        permissions=["change"],
    )
    def disable(self, request, queryset):
        count = queryset.update(is_enabled=False)
        self.message_user(
            request,
            f"Отключено автомобилей: {count}.",
        )


@admin.register(Maintenance)
class MaintenanceAdmin(admin.ModelAdmin):
    form = MaintenanceForm
    list_display = (
        "car",
        "start_time",
        "end_time",
        "description",
        "is_cancelled",
    )
    list_filter = ("is_cancelled", "start_time")
    search_fields = (
        "car__license_plate",
        "car__brand",
        "description",
    )
    list_select_related = ("car",)
    actions = ["cancel"]

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(
        description="Отменить выбранные периоды ТО",
        permissions=["change"],
    )
    def cancel(self, request, queryset):
        count = queryset.filter(
            is_cancelled=False
        ).update(is_cancelled=True)
        self.message_user(
            request,
            f"Отменено периодов ТО: {count}.",
        )


@admin.register(Rental)
class RentalAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "car",
        "user",
        "start_time",
        "end_time",
        "status",
        "late",
        "total_price",
    )
    list_select_related = ("car", "user")
    list_filter = ("status", "start_time")
    search_fields = (
        "=id",
        "user__username",
        "car__license_plate",
    )
    readonly_fields = (
        "car",
        "user",
        "start_time",
        "end_time",
        "status",
        "hourly_rate",
        "daily_rate", "pricing_method", "billed_hours", "full_days",
        "remaining_hours", "days_price", "remainder_price", "remainder_capped",
        "base_price", "discount_percent", "discount_amount",
        "total_price",
        "created_at",
    )
    actions = ["issue", "receive", "cancel"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(boolean=True, description="Просрочка")
    def late(self, obj):
        return obj.overdue

    def apply_transition(self, request, queryset, target):
        count = 0
        rental_ids = list(
            queryset.order_by("pk").values_list("pk", flat=True)
        )

        for rental_id in rental_ids:
            try:
                change_status(request.user, rental_id, target)
            except ValidationError as error:
                self.message_user(
                    request,
                    f"№{rental_id}: {error.messages[0]}",
                    messages.ERROR,
                )
            else:
                count += 1

        if count:
            self.message_user(
                request,
                f"Изменено аренд: {count}.",
                messages.SUCCESS,
            )

    @admin.action(
        description="Выдать автомобиль",
        permissions=["change"],
    )
    def issue(self, request, queryset):
        self.apply_transition(
            request, queryset, Rental.Status.ACTIVE
        )

    @admin.action(
        description="Принять автомобиль",
        permissions=["change"],
    )
    def receive(self, request, queryset):
        self.apply_transition(
            request, queryset, Rental.Status.COMPLETED
        )

    @admin.action(
        description="Отменить бронь",
        permissions=["change"],
    )
    def cancel(self, request, queryset):
        self.apply_transition(
            request, queryset, Rental.Status.CANCELLED
        )


@admin.register(StatusLog)
class StatusLogAdmin(admin.ModelAdmin):
    list_display = (
        "rental",
        "old_status",
        "new_status",
        "changed_by",
        "changed_at",
    )
    list_filter = ("new_status", "changed_at")
    search_fields = (
        "=rental__id",
        "rental__car__license_plate",
        "changed_by__username",
    )
    list_select_related = ("rental__car", "changed_by")
    readonly_fields = (
        "rental",
        "old_status",
        "new_status",
        "changed_by",
        "changed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ContactRequest)
class ContactRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "phone", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("name", "phone", "comment")
    readonly_fields = ("name", "phone", "comment", "created_at")
    fields = ("name", "phone", "comment", "created_at", "status")

    def has_add_permission(self, request):
        return False

def administrator_access(request):
    """Сотрудники работают в кабинете сайта, админка доступна суперпользователю."""
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = administrator_access
