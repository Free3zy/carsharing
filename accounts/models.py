from django.conf import settings
from django.db import models
from .private_storage import PrivateDocumentStorage, document_path


class ClientProfile(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Не проверен"
        PENDING = "pending", "На проверке"
        APPROVED = "approved", "Данные подтверждены"
        REJECTED = "rejected", "Нужны исправления"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="client_profile", verbose_name="Клиент")
    full_name = models.CharField("ФИО", max_length=160)
    phone = models.CharField("Телефон", max_length=20)
    email = models.EmailField("Email", blank=True)
    license_number = models.CharField("Номер водительского удостоверения", max_length=10)
    license_issued = models.DateField("Дата выдачи", null=True, blank=True)
    license_expires = models.DateField("Действительно до", null=True, blank=True)
    document_front = models.FileField("Лицевая сторона удостоверения", storage=PrivateDocumentStorage(), upload_to=document_path, blank=True)
    passport_image = models.FileField("Паспорт — страница с фотографией", storage=PrivateDocumentStorage(), upload_to=document_path, blank=True)
    document_back = models.FileField("Обратная сторона удостоверения", storage=PrivateDocumentStorage(), upload_to=document_path, blank=True)
    status = models.CharField("Состояние проверки", max_length=12, choices=Status.choices, default=Status.DRAFT)
    revision = models.PositiveIntegerField("Версия данных", default=0, editable=False)
    review_comment = models.TextField("Комментарий сотрудника", blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="checked_clients", verbose_name="Проверил")
    reviewed_at = models.DateTimeField("Дата решения", null=True, blank=True)
    submitted_at = models.DateTimeField("Отправлено", null=True, blank=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "проверка клиента"
        verbose_name_plural = "Проверки клиентов"
        ordering = ["-submitted_at", "-pk"]

    @property
    def can_book(self):
        # Сроки и соответствие документов проверяет сотрудник вручную.
        return self.status == self.Status.APPROVED and bool(
            self.full_name and self.phone and self.email
            and self.document_front and self.passport_image
        )

    def __str__(self):
        return f"{self.user.username} · {self.get_status_display()}"


class ClientReviewLog(models.Model):
    profile = models.ForeignKey(ClientProfile, on_delete=models.CASCADE, related_name="checks", verbose_name="Профиль")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, verbose_name="Автор")
    revision = models.PositiveIntegerField("Версия")
    status = models.CharField("Состояние", max_length=12, choices=ClientProfile.Status.choices)
    comment = models.TextField("Комментарий", blank=True)
    created_at = models.DateTimeField("Дата", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "событие проверки"
        verbose_name_plural = "История проверки клиентов"
