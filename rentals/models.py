from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Car(models.Model):
    brand = models.CharField("Марка", max_length=60)
    model = models.CharField("Модель", max_length=60)
    license_plate = models.CharField("Госномер", max_length=16, unique=True)
    price_per_hour = models.DecimalField("Цена за час, ₽", max_digits=9, decimal_places=2,
                                         validators=[MinValueValidator(Decimal("0.01"))])
    is_enabled = models.BooleanField("Принимает брони", default=True)

    class Meta:
        verbose_name, verbose_name_plural = "автомобиль", "Автомобили"
        ordering = ["brand", "model", "license_plate"]
        constraints = [models.CheckConstraint(condition=Q(price_per_hour__gt=0), name="car_rate_positive")]

    def __str__(self):
        return f"{self.brand} {self.model} · {self.license_plate}"


class Rental(models.Model):
    class Status(models.TextChoices):
        BOOKED = "booked", "Забронирована"
        ACTIVE = "active", "Выдана"
        COMPLETED = "completed", "Завершена"
        CANCELLED = "cancelled", "Отменена"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                             related_name="rentals", verbose_name="Клиент")
    car = models.ForeignKey(Car, on_delete=models.PROTECT, related_name="rentals", verbose_name="Автомобиль")
    start_time = models.DateTimeField("Начало")
    end_time = models.DateTimeField("Окончание")
    status = models.CharField("Статус", max_length=12, choices=Status.choices, default=Status.BOOKED)
    hourly_rate = models.DecimalField("Тариф при брони, ₽/ч", max_digits=9, decimal_places=2)
    total_price = models.DecimalField("Стоимость, ₽", max_digits=12, decimal_places=2)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name, verbose_name_plural = "аренда", "Аренды"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["car", "status", "start_time"]),
                   models.Index(fields=["user", "status", "start_time"])]
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="rental_order"),
            models.UniqueConstraint(fields=["car"], condition=Q(status="active"), name="one_active_car"),
            models.UniqueConstraint(fields=["user"], condition=Q(status="active"), name="one_active_user"),
        ]

    @property
    def overdue(self):
        return self.status == self.Status.ACTIVE and self.end_time <= timezone.now()

    def __str__(self):
        return f"Аренда №{self.pk} · {self.car}"


class Maintenance(models.Model):
    car = models.ForeignKey(Car, on_delete=models.PROTECT, related_name="maintenance", verbose_name="Автомобиль")
    start_time = models.DateTimeField("Начало")
    end_time = models.DateTimeField("Окончание")
    description = models.TextField("Вид работ")
    is_cancelled = models.BooleanField("Отменено", default=False)

    class Meta:
        verbose_name, verbose_name_plural = "период ТО", "Техническое обслуживание"
        ordering = ["-start_time"]
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="maint_order")]

    def __str__(self):
        return f"ТО · {self.car}"


class StatusLog(models.Model):
    rental = models.ForeignKey(Rental, on_delete=models.PROTECT, related_name="logs", verbose_name="Аренда")
    old_status = models.CharField("Было", max_length=12, choices=Rental.Status.choices, blank=True)
    new_status = models.CharField("Стало", max_length=12, choices=Rental.Status.choices)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   related_name="status_changes", verbose_name="Автор")
    changed_at = models.DateTimeField("Дата", auto_now_add=True)

    class Meta:
        verbose_name, verbose_name_plural = "событие", "История статусов"
        ordering = ["changed_at", "pk"]

    def __str__(self):
        return f"№{self.rental_id} · {self.get_new_status_display()}"
