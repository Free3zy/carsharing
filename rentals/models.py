from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Car(models.Model):
    class CarClass(models.TextChoices):
        ECONOMY = "economy", "Эконом"
        COMFORT = "comfort", "Комфорт"
        CROSSOVER = "crossover", "Кроссовер"
        BUSINESS = "business", "Бизнес"

    class Transmission(models.TextChoices):
        AUTOMATIC = "automatic", "Автомат"
        MANUAL = "manual", "Механика"

    class DriveType(models.TextChoices):
        FRONT = "front", "Передний"
        REAR = "rear", "Задний"
        ALL = "all", "Полный"

    brand = models.CharField("Марка", max_length=60)
    model = models.CharField("Модель", max_length=60)
    license_plate = models.CharField(
        "Госномер", max_length=16, unique=True
    )
    car_class = models.CharField(
        "Класс автомобиля",
        max_length=16,
        choices=CarClass.choices,
        default=CarClass.ECONOMY,
    )
    price_per_hour = models.DecimalField(
        "Цена за час, ₽",
        max_digits=9,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    price_per_day = models.DecimalField(
        "Цена за сутки, ₽", max_digits=9, decimal_places=2,
        null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Если не задана, временно используются 24 часовых тарифа.",
    )
    is_enabled = models.BooleanField("Принимает брони", default=True)

    image = models.ImageField(
        "Главная фотография",
        upload_to="cars/",
        blank=True,
    )
    image_url = models.URLField(
        "Ссылка на фотографию",
        max_length=1000,
        blank=True,
        help_text="Используется, если главная фотография не загружена.",
    )

    transmission = models.CharField(
        "Коробка передач",
        max_length=16,
        choices=Transmission.choices,
        blank=True,
    )
    seats = models.PositiveSmallIntegerField(
        "Количество мест",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(9)],
    )
    drive_type = models.CharField(
        "Привод",
        max_length=16,
        choices=DriveType.choices,
        blank=True,
    )
    fuel_type = models.CharField(
        "Вид топлива",
        max_length=40,
        blank=True,
        help_text="Например: АИ-95, дизель, электричество.",
    )
    air_conditioning = models.BooleanField(
        "Кондиционер",
        null=True,
        blank=True,
    )
    description = models.TextField("Описание", blank=True)

    class Meta:
        verbose_name = "автомобиль"
        verbose_name_plural = "Автомобили"
        ordering = ["brand", "model", "license_plate"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price_per_hour__gt=0),
                name="car_rate_positive",
            ),
            models.CheckConstraint(
                condition=Q(price_per_day__isnull=True) | Q(price_per_day__gt=0),
                name="car_day_rate_positive",
            )
        ]

    def __str__(self):
        return f"{self.brand} {self.model} · {self.license_plate}"


class CarPhoto(models.Model):
    car = models.ForeignKey(
        Car,
        on_delete=models.CASCADE,
        related_name="photos",
        verbose_name="Автомобиль",
    )
    image = models.ImageField(
        "Фотография",
        upload_to="cars/gallery/",
    )
    caption = models.CharField(
        "Подпись",
        max_length=120,
        blank=True,
    )
    position = models.PositiveSmallIntegerField(
        "Порядок",
        default=0,
    )

    class Meta:
        verbose_name = "фотография автомобиля"
        verbose_name_plural = "Фотографии автомобилей"
        ordering = ["position", "pk"]

    def __str__(self):
        return self.caption or f"Фото автомобиля №{self.car_id}"


class Rental(models.Model):
    class Status(models.TextChoices):
        BOOKED = "booked", "Забронирована"
        ACTIVE = "active", "Выдана"
        COMPLETED = "completed", "Завершена"
        CANCELLED = "cancelled", "Отменена"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rentals",
        verbose_name="Клиент",
    )
    car = models.ForeignKey(
        Car,
        on_delete=models.PROTECT,
        related_name="rentals",
        verbose_name="Автомобиль",
    )
    start_time = models.DateTimeField("Начало")
    end_time = models.DateTimeField("Окончание")
    status = models.CharField(
        "Статус",
        max_length=12,
        choices=Status.choices,
        default=Status.BOOKED,
    )
    hourly_rate = models.DecimalField(
        "Тариф при брони, ₽/ч",
        max_digits=9,
        decimal_places=2,
    )
    total_price = models.DecimalField(
        "Стоимость, ₽",
        max_digits=12,
        decimal_places=2,
    )
    # Снимок расчёта: NULL у исторических броней, суммы не пересчитываются.
    billed_hours = models.PositiveIntegerField("Оплачиваемых часов", null=True, blank=True, editable=False)
    base_price = models.DecimalField("Стоимость без скидки, ₽", max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    discount_percent = models.DecimalField("Скидка, %", max_digits=5, decimal_places=2, null=True, blank=True, editable=False)
    discount_amount = models.DecimalField("Сумма скидки, ₽", max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    daily_rate = models.DecimalField("Тариф при брони, ₽/сутки", max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    full_days = models.PositiveIntegerField("Полных суток", null=True, blank=True, editable=False)
    remaining_hours = models.PositiveSmallIntegerField("Часов в остатке", null=True, blank=True, editable=False)
    days_price = models.DecimalField("Стоимость полных суток, ₽", max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    remainder_price = models.DecimalField("Стоимость остатка, ₽", max_digits=12, decimal_places=2, null=True, blank=True, editable=False)
    remainder_capped = models.BooleanField("Остаток ограничен суточным тарифом", null=True, blank=True, editable=False)
    pricing_method = models.CharField("Метод расчёта", max_length=20, blank=True, default="", editable=False)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "аренда"
        verbose_name_plural = "Аренды"
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["car", "status", "start_time"]),
            models.Index(fields=["user", "status", "start_time"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="rental_order",
            ),
            models.UniqueConstraint(
                fields=["car"],
                condition=Q(status="active"),
                name="one_active_car",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="active"),
                name="one_active_user",
            ),
        ]

    @property
    def overdue(self):
        return (
            self.status == self.Status.ACTIVE
            and self.end_time <= timezone.now()
        )

    def __str__(self):
        return f"Аренда №{self.pk} · {self.car}"


class Maintenance(models.Model):
    car = models.ForeignKey(
        Car,
        on_delete=models.PROTECT,
        related_name="maintenance",
        verbose_name="Автомобиль",
    )
    start_time = models.DateTimeField("Начало")
    end_time = models.DateTimeField("Окончание")
    description = models.TextField("Вид работ")
    is_cancelled = models.BooleanField("Отменено", default=False)

    class Meta:
        verbose_name = "период ТО"
        verbose_name_plural = "Техническое обслуживание"
        ordering = ["-start_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="maint_order",
            )
        ]

    def __str__(self):
        return f"ТО · {self.car}"


class StatusLog(models.Model):
    rental = models.ForeignKey(
        Rental,
        on_delete=models.PROTECT,
        related_name="logs",
        verbose_name="Аренда",
    )
    old_status = models.CharField(
        "Было",
        max_length=12,
        choices=Rental.Status.choices,
        blank=True,
    )
    new_status = models.CharField(
        "Стало",
        max_length=12,
        choices=Rental.Status.choices,
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="status_changes",
        verbose_name="Автор",
    )
    changed_at = models.DateTimeField("Дата", auto_now_add=True)

    class Meta:
        verbose_name = "событие"
        verbose_name_plural = "История статусов"
        ordering = ["changed_at", "pk"]

    def __str__(self):
        return f"№{self.rental_id} · {self.get_new_status_display()}"


class ContactRequest(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Новая"
        IN_PROGRESS = "in_progress", "В работе"
        PROCESSED = "processed", "Обработана"

    name = models.CharField("Имя", max_length=100)
    phone = models.CharField("Телефон", max_length=32)
    comment = models.TextField(
        "Комментарий",
        max_length=2000,
        blank=True,
    )
    status = models.CharField(
        "Состояние заявки",
        max_length=16,
        choices=Status.choices,
        default=Status.NEW,
    )
    created_at = models.DateTimeField(
        "Получена",
        auto_now_add=True,
    )

    class Meta:
        verbose_name = "заявка на консультацию"
        verbose_name_plural = "Заявки на консультацию"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"Заявка №{self.pk} · {self.name}"