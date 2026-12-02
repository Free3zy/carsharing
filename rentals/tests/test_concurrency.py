from accounts.test_helpers import approved_client
"""Настоящие POST из двух потоков. У каждого своё соединение с файловой БД."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from rentals.rules import check_booking
from rentals.services import book, change_status
from django.core.exceptions import ValidationError

from rentals.models import Car, Maintenance, Rental, StatusLog
from .test_workflows import HOUR, maintenance_data


class ConcurrentWrites(TransactionTestCase):
    def setUp(self):
        self.car = Car.objects.create(brand="Kia", model="Rio", license_plate="А101", price_per_hour=450)
        self.t = (timezone.now() + timedelta(days=1)).replace(second=0, microsecond=0)
        self.a = self.session(get_user_model().objects.create_user("anna"))
        self.b = self.session(get_user_model().objects.create_user("boris"))

    @staticmethod
    def session(user):
        approved_client(user)
        client = Client()
        client.force_login(user)
        return client

    def booking(self, client, car):
        return client, reverse("rentals:book", args=[car.pk]), {
            "start_time": self.t.isoformat(), "end_time": (self.t + HOUR).isoformat()}

    def together(self, left, right):
        gate = Barrier(2, timeout=10)

        def post(job):
            client, url, data = job
            try:
                gate.wait()
                return client.post(url, data).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(post, (left, right)))
        self.assertCountEqual(results, [200, 302])  # Ошибка формы и успешное перенаправление.

    def test_two_clients_one_car(self):
        # Оба запроса уже прошли проверку формы перед входом в сервис.
        forms_ready = Barrier(2, timeout=10)

        def pass_form(*args):
            check_booking(*args)
            forms_ready.wait()

        with patch("rentals.forms.check_booking", side_effect=pass_form):
            self.together(self.booking(self.a, self.car), self.booking(self.b, self.car))
        self.assertEqual((Rental.objects.count(), StatusLog.objects.count()), (1, 1))

    def test_one_client_two_cars(self):
        other = Car.objects.create(brand="Lada", model="Vesta", license_plate="В202", price_per_hour=390)
        another_session = self.session(get_user_model().objects.get(username="anna"))
        self.together(self.booking(self.a, self.car), self.booking(another_session, other))
        self.assertEqual(Rental.objects.count(), 1)

    def test_booking_competes_with_admin_maintenance(self):
        admin = self.session(get_user_model().objects.create_superuser("operator"))
        maintenance = admin, reverse("admin:rentals_maintenance_add"), maintenance_data(self.car, self.t, self.t + HOUR)
        self.together(self.booking(self.a, self.car), maintenance)
        self.assertEqual(Rental.objects.count() + Maintenance.objects.count(), 1)
        self.assertEqual(StatusLog.objects.count(), Rental.objects.count())


    def test_simultaneous_pickup(self):
        user = get_user_model().objects.get(username="anna")
        staff = get_user_model().objects.create_superuser("operator")
        rental = book(user, self.car.pk, self.t, self.t + HOUR)
        gate = Barrier(2, timeout=10)

        def issue(_):
            try:
                gate.wait()
                change_status(staff, rental.pk, Rental.Status.ACTIVE)
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with patch("django.utils.timezone.now", return_value=self.t), ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(issue, range(2))), [True, False])
        self.assertEqual(rental.logs.filter(new_status=Rental.Status.ACTIVE).count(), 1)
