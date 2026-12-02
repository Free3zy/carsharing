from accounts.test_helpers import approved_client
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from rentals.forms import BookingForm
from rentals.models import Car, Maintenance, Rental, StatusLog
from rentals.services import book, change_status, fleet_with_state

HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
S = Rental.Status


class Workflows(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.a = users.create_user("anna")
        self.b = users.create_user("boris")
        self.staff = users.create_superuser("operator")
        for user in (self.a, self.b, self.staff):
            approved_client(user)
        self.car = Car.objects.create(brand="Kia", model="Rio", license_plate="А101", price_per_hour=450)
        self.other = Car.objects.create(brand="Lada", model="Vesta", license_plate="В202", price_per_hour=390)
        self.t = (timezone.now() + timedelta(days=1)).replace(second=0, microsecond=0)

    def reserve(self):
        return book(self.a, self.car.pk, self.t, self.t + HOUR)

    def test_price_snapshot_rounds_up(self):
        r = book(self.a, self.car.pk, self.t, self.t + HOUR + MIN)
        self.car.price_per_hour = 650
        self.car.save()
        r.refresh_from_db()
        self.assertEqual((r.hourly_rate, r.total_price), (Decimal("450.00"), Decimal("900.00")))
        self.assertEqual((r.logs.get().old_status, r.logs.get().changed_by), ("", self.a))

    def test_server_ignores_tampered_fields(self):
        self.client.force_login(self.a)
        response = self.client.post(reverse("rentals:book", args=[self.car.pk]), {
            "start_time": self.t.isoformat(), "end_time": (self.t + HOUR).isoformat(),
            "user": self.b.pk, "car": self.other.pk, "hourly_rate": 1, "total_price": 1, "status": "active",
        })
        self.assertEqual(response.status_code, 302)
        r = Rental.objects.get()
        self.assertEqual((r.user, r.car, r.status, r.total_price), (self.a, self.car, S.BOOKED, 450))

    def test_overlaps_and_adjacent(self):
        self.reserve()
        for start, end in [(self.t, self.t + HOUR), (self.t - HOUR, self.t + MIN),
                           (self.t + MIN, self.t + 2 * HOUR), (self.t - HOUR, self.t + 2 * HOUR)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                book(self.b, self.car.pk, start, end)
        book(self.b, self.car.pk, self.t + HOUR, self.t + 2 * HOUR)
        self.assertEqual(Rental.objects.count(), 2)

    def test_same_client_different_car(self):
        self.reserve()
        with self.assertRaisesMessage(ValidationError, "У вас уже есть аренда"):
            book(self.a, self.other.pk, self.t, self.t + HOUR)

    def test_duration_and_past(self):
        for start, end in [(self.t, self.t), (self.t, self.t - HOUR), (self.t, self.t + 59 * MIN),
                           (self.t, self.t + timedelta(days=14) + MIN), (self.t - timedelta(days=2), self.t)]:
            form = BookingForm({"start_time": start, "end_time": end}, car=self.car, user=self.a)
            with self.subTest(start=start, end=end):
                self.assertFalse(form.is_valid())
        r = book(self.a, self.car.pk, self.t, self.t + timedelta(days=14))
        self.assertEqual(r.total_price, Decimal("128520.00"))

    def test_anonymous_disabled_and_history(self):
        self.assertEqual(self.client.get(reverse("rentals:book", args=[self.car.pk])).status_code, 302)
        self.reserve()
        with self.assertRaises(ProtectedError):
            self.car.delete()
        self.car.is_enabled = False
        self.car.save()
        with self.assertRaisesMessage(ValidationError, "отключён"):
            book(self.b, self.car.pk, self.t + 2 * HOUR, self.t + 3 * HOUR)

    def test_maintenance_blocks_only_its_period(self):
        m = Maintenance.objects.create(car=self.car, start_time=self.t, end_time=self.t + HOUR, description="Тормоза")
        with self.assertRaisesMessage(ValidationError, "обслуживание"):
            self.reserve()
        book(self.b, self.car.pk, self.t + HOUR, self.t + 2 * HOUR)
        m.is_cancelled = True
        m.save()
        self.reserve()

    def test_cancel_and_terminal_states(self):
        r = self.reserve()
        with self.assertRaises(PermissionDenied):
            change_status(self.a, r.pk, S.CANCELLED)
        with self.assertRaises(ValidationError):
            change_status(self.staff, r.pk, S.COMPLETED)
        change_status(self.staff, r.pk, S.CANCELLED)
        with self.assertRaises(ValidationError):
            change_status(self.staff, r.pk, S.ACTIVE)
        self.reserve()
        self.assertEqual(list(r.logs.values_list("new_status", flat=True)), [S.BOOKED, S.CANCELLED])

    def test_issue_conditions_and_return(self):
        r = self.reserve()
        with self.assertRaisesMessage(ValidationError, "не наступило"):
            change_status(self.staff, r.pk, S.ACTIVE)
        with patch("django.utils.timezone.now", return_value=self.t):
            Car.objects.filter(pk=self.car.pk).update(is_enabled=False)
            with self.assertRaisesMessage(ValidationError, "отключён"):
                change_status(self.staff, r.pk, S.ACTIVE)
            Car.objects.filter(pk=self.car.pk).update(is_enabled=True)
            # Имитация импортированного противоречивого расписания, защиту проверяем при выдаче.
            m = Maintenance.objects.create(car=self.car, start_time=self.t, end_time=self.t + MIN)
            with self.assertRaisesMessage(ValidationError, "на ТО"):
                change_status(self.staff, r.pk, S.ACTIVE)
            m.is_cancelled = True
            m.save()
            change_status(self.staff, r.pk, S.ACTIVE)
            change_status(self.staff, r.pk, S.COMPLETED)
            with self.assertRaises(ValidationError):
                change_status(self.staff, r.pk, S.ACTIVE)
        self.assertEqual(list(r.logs.values_list("changed_by_id", flat=True)),
                         [self.a.pk, self.staff.pk, self.staff.pk])

    def test_overdue_blocks_new_booking_and_both_pickups(self):
        r = self.reserve()
        next_car = book(self.b, self.car.pk, self.t + HOUR, self.t + 2 * HOUR)
        next_user = book(self.a, self.other.pk, self.t + HOUR, self.t + 2 * HOUR)
        with patch("django.utils.timezone.now", return_value=self.t):
            change_status(self.staff, r.pk, S.ACTIVE)
        with patch("django.utils.timezone.now", return_value=self.t + HOUR):
            self.assertTrue(Rental.objects.get(pk=r.pk).overdue)
            self.assertTrue(fleet_with_state().get(pk=self.car.pk).late)
            with self.assertRaisesMessage(ValidationError, "не вернули"):
                book(self.b, self.car.pk, self.t + 3 * HOUR, self.t + 4 * HOUR)
            for item in (next_car, next_user):
                with self.assertRaises(ValidationError):
                    change_status(self.staff, item.pk, S.ACTIVE)
            change_status(self.staff, r.pk, S.COMPLETED)
            change_status(self.staff, next_car.pk, S.ACTIVE)
            book(self.a, self.car.pk, self.t + 3 * HOUR, self.t + 4 * HOUR)

    def test_private_lists_details_and_admin(self):
        r = self.reserve()
        self.client.force_login(self.b)
        self.assertNotContains(self.client.get(reverse("rentals:mine")), self.car.license_plate)
        self.assertEqual(self.client.get(reverse("rentals:detail", args=[r.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)
        self.client.force_login(self.a)
        self.assertContains(self.client.get(reverse("rentals:detail", args=[r.pk])), self.car.license_plate)

    def test_admin_actions_and_readonly_log(self):
        r = self.reserve()
        self.client.force_login(self.staff)
        url = reverse("admin:rentals_rental_changelist")
        with patch("django.utils.timezone.now", return_value=self.t):
            for action, state in [("issue", S.ACTIVE), ("receive", S.COMPLETED)]:
                self.client.post(url, {"action": action, "_selected_action": [r.pk]}, follow=True)
                r.refresh_from_db()
                self.assertEqual(r.status, state)
        self.assertEqual(self.client.post(reverse("admin:rentals_statuslog_change",
                         args=[r.logs.first().pk]), {"new_status": "cancelled"}).status_code, 403)

    def test_failed_log_rolls_back_both_operations(self):
        with patch.object(StatusLog.objects, "create", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.reserve()
        self.assertFalse(Rental.objects.exists())
        r = self.reserve()
        with patch.object(StatusLog.objects, "create", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            change_status(self.staff, r.pk, S.CANCELLED)
        r.refresh_from_db()
        self.assertEqual((r.status, r.logs.count()), (S.BOOKED, 1))

    def test_fleet_shows_waiting_only_in_booked_slot(self):
        self.reserve()
        self.assertFalse(fleet_with_state().get(pk=self.car.pk).waiting)
        with patch("django.utils.timezone.now", return_value=self.t):
            self.assertTrue(fleet_with_state().get(pk=self.car.pk).waiting)


def maintenance_data(car, start, end):
    data = {"car": car.pk, "description": "Диагностика", "_save": "Сохранить"}
    for key, value in [("start_time", start), ("end_time", end)]:
        local = timezone.localtime(value)
        data.update({key + "_0": local.strftime("%Y-%m-%d"), key + "_1": local.strftime("%H:%M:%S")})
    return data


class MaintenanceAdminTests(TestCase):
    def test_admin_checks_overlap_and_cancel(self):
        staff = get_user_model().objects.create_superuser("operator")
        approved_client(staff)
        self.client.force_login(staff)
        car = Car.objects.create(brand="Kia", model="Rio", license_plate="А101", price_per_hour=450)
        t = (timezone.now() + timedelta(days=1)).replace(microsecond=0)
        book(staff, car.pk, t, t + HOUR)
        url = reverse("admin:rentals_maintenance_add")
        for start, end in [(t, t + HOUR), (t, t)]:
            self.assertEqual(self.client.post(url, maintenance_data(car, start, end)).status_code, 200)
        self.assertFalse(Maintenance.objects.exists())
        data = maintenance_data(car, t + HOUR, t + 2 * HOUR)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.post(url, data), "другим ТО")
        m = Maintenance.objects.get()
        self.client.post(reverse("admin:rentals_maintenance_changelist"),
                         {"action": "cancel", "_selected_action": [m.pk]})
        self.assertEqual(self.client.post(url, data).status_code, 302)
