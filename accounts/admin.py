from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from .models import ClientProfile, ClientReviewLog


@admin.register(ClientProfile)
class ClientProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "full_name", "status", "license_expires", "submitted_at")
    list_filter = ("status",)
    search_fields = ("user__username", "full_name", "phone")
    fields = ("user", "full_name", "phone", "email", "license_number", "license_issued", "license_expires", "status", "review_comment", "reviewed_by", "reviewed_at", "review_link")
    readonly_fields = fields

    @admin.display(description="Проверка")
    def review_link(self, obj):
        return format_html('<a href="{}">Открыть проверку клиента</a>', reverse("accounts:client_review", args=[obj.pk]))

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClientReviewLog)
class ClientReviewLogAdmin(admin.ModelAdmin):
    list_display = ("profile", "actor", "revision", "status", "created_at")
    readonly_fields = ("profile", "actor", "revision", "status", "comment", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
