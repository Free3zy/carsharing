from django.core.management.base import BaseCommand
from django.db import transaction

from rentals.models import Car


class Command(BaseCommand):
    help = "Добавляет четыре демонстрационных автомобиля без изменения существующих записей."

    @transaction.atomic
    def handle(self, *args, **options):
        fleet = [
            ("Kia", "Rio", "А101ЕК196", 450),
            ("Lada", "Vesta", "В202ЕК196", 390),
            ("Renault", "Logan", "Е303ЕК196", 420),
            ("Škoda", "Rapid", "К404ЕК196", 520),
        ]
        count = 0
        for brand, model, plate, rate in fleet:
            _, created = Car.objects.get_or_create(
                license_plate=plate, defaults={"brand": brand, "model": model, "price_per_hour": rate}
            )
            count += int(created)
        self.stdout.write(self.style.SUCCESS(f"Добавлено автомобилей: {count}."))
