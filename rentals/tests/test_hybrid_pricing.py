from accounts.test_helpers import approved_client
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from rentals.models import Car, Rental, StatusLog
from rentals.pricing import calculate_price
from rentals.services import book, change_status


class HybridCalculationTests(SimpleTestCase):
    def setUp(self):
        self.start = timezone.now().replace(microsecond=0)

    def quote(self, duration, daily='2500.00'):
        return calculate_price(Decimal('390.00'), self.start, self.start + duration, daily)

    def test_73_hours_and_discount(self):
        q = self.quote(timedelta(hours=73))
        self.assertEqual((q['full_days'], q['remaining_hours']), (3, 1))
        self.assertEqual(q['days_price'], Decimal('7500.00'))
        self.assertEqual(q['remainder_price'], Decimal('390.00'))
        self.assertEqual(q['base_price'], Decimal('7890.00'))
        self.assertEqual(q['discount_amount'], Decimal('236.70'))
        self.assertEqual(q['total'], Decimal('7653.30'))

    def test_remainder_cap(self):
        q = self.quote(timedelta(hours=82))
        self.assertEqual(q['remaining_hours'], 10)
        self.assertEqual(q['remainder_price'], Decimal('2500.00'))
        self.assertTrue(q['remainder_capped'])
        self.assertEqual(q['base_price'], Decimal('10000.00'))
        self.assertEqual(q['total'], Decimal('9700.00'))

    def test_exact_day_has_no_remainder(self):
        q = self.quote(timedelta(days=1))
        self.assertEqual((q['full_days'], q['remaining_hours']), (1, 0))
        self.assertEqual(q['remainder_price'], Decimal('0.00'))
        self.assertFalse(q['remainder_capped'])
        self.assertEqual(q['total'], Decimal('2500.00'))

    def test_short_rental_cap(self):
        q = self.quote(timedelta(hours=23))
        self.assertEqual(q['full_days'], 0)
        self.assertEqual(q['total'], Decimal('2500.00'))
        self.assertTrue(q['remainder_capped'])

    def test_rounding_and_discount_threshold_are_separate(self):
        before = self.quote(timedelta(hours=47, minutes=59))
        after = self.quote(timedelta(hours=48))
        self.assertEqual(before['hours'], 48)
        self.assertEqual(before['remaining_hours'], 24)
        self.assertEqual(before['discount_percent'], Decimal('0'))
        self.assertEqual(before['total'], Decimal('5000.00'))
        self.assertEqual(after['discount_percent'], Decimal('3'))
        self.assertEqual(after['total'], Decimal('4850.00'))

    def test_one_second_rounds_remainder_up(self):
        q = self.quote(timedelta(days=3, seconds=1))
        self.assertEqual(q['remaining_hours'], 1)
        self.assertEqual(q['base_price'], Decimal('7890.00'))

    def test_all_discount_boundaries(self):
        for days, percent in [(2, '3'), (4, '7'), (7, '10'), (11, '15')]:
            with self.subTest(days=days):
                self.assertEqual(self.quote(timedelta(days=days))['discount_percent'], Decimal(percent))
                self.assertLess(self.quote(timedelta(days=days, seconds=-1))['discount_percent'], Decimal(percent))

    def test_fourteen_days(self):
        q = self.quote(timedelta(days=14))
        self.assertEqual(q['base_price'], Decimal('35000.00'))
        self.assertEqual(q['total'], Decimal('29750.00'))

    def test_duration_limits(self):
        for duration in [timedelta(0), timedelta(minutes=59), timedelta(days=14, seconds=1)]:
            with self.subTest(duration=duration), self.assertRaises(ValidationError):
                self.quote(duration)
        self.assertEqual(self.quote(timedelta(hours=1))['total'], Decimal('390.00'))

    def test_missing_daily_rate_uses_24_hourly_rates(self):
        q = self.quote(timedelta(hours=73), None)
        self.assertTrue(q['daily_rate_fallback'])
        self.assertEqual(q['daily_rate'], Decimal('9360.00'))
        self.assertEqual(q['base_price'], Decimal('28470.00'))

    def test_invalid_rates(self):
        for rate in ['0', '-1', 'NaN', 'Infinity', 'bad', '0.001']:
            with self.subTest(rate=rate), self.assertRaises(ValidationError):
                self.quote(timedelta(hours=1), rate)

    def test_money_rounding(self):
        q = calculate_price(Decimal('0.01'), self.start, self.start + timedelta(days=2), Decimal('0.24'))
        self.assertEqual(q['discount_amount'], Decimal('0.01'))
        self.assertEqual(q['total'], Decimal('0.47'))


class HybridBookingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('hybrid-client')
        approved_client(self.user)
        self.staff = get_user_model().objects.create_superuser('hybrid-operator')
        self.car = Car.objects.create(brand='Lada', model='Vesta', license_plate='TEST-HYBRID', price_per_hour=390, price_per_day=2500)
        self.start = (timezone.now() + timedelta(days=2)).replace(second=0, microsecond=0)
        self.end = self.start + timedelta(hours=73)

    def test_snapshot_and_price_changes(self):
        r = book(self.user, self.car.pk, self.start, self.end)
        Car.objects.filter(pk=self.car.pk).update(price_per_hour=900, price_per_day=8000)
        r.refresh_from_db()
        self.assertEqual(r.hourly_rate, Decimal('390.00'))
        self.assertEqual(r.daily_rate, Decimal('2500.00'))
        self.assertEqual(r.total_price, Decimal('7653.30'))
        self.assertEqual(r.pricing_method, 'hybrid_v1')
        self.assertEqual(r.logs.count(), 1)

    def test_cancel_does_not_change_price(self):
        r = book(self.user, self.car.pk, self.start, self.end)
        change_status(self.staff, r.pk, Rental.Status.CANCELLED)
        r.refresh_from_db()
        self.assertEqual(r.total_price, Decimal('7653.30'))
        self.assertEqual(r.logs.count(), 2)

    def test_price_fields_cannot_be_tampered_with(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('rentals:book', args=[self.car.pk]), {
            'start_time': self.start.isoformat(), 'end_time': self.end.isoformat(),
            'total_price': '1', 'daily_rate': '1', 'discount_percent': '100',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Rental.objects.get().total_price, Decimal('7653.30'))

    def test_public_page_and_confirmation_agree(self):
        params = {'start': self.start.isoformat(), 'end': self.end.isoformat()}
        public = self.client.get(reverse('rentals:car_detail', args=[self.car.pk]), params)
        self.assertEqual(public.status_code, 200)
        self.assertContains(public, 'Скидка за длительность')
        self.assertEqual(public.context['quote']['total'], Decimal('7653.30'))
        self.client.force_login(self.user)
        confirmation = self.client.get(reverse('rentals:book', args=[self.car.pk]), params)
        self.assertEqual(confirmation.status_code, 200)
        self.assertEqual(confirmation.context['quote']['total'], public.context['quote']['total'])

    def test_legacy_rental_keeps_price_and_has_no_daily_snapshot(self):
        r = Rental.objects.create(user=self.user, car=self.car, start_time=self.start, end_time=self.end, hourly_rate=390, total_price=27615)
        self.client.force_login(self.user)
        response = self.client.get(reverse('rentals:detail', args=[r.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Первоначальная сумма сохранена')
        r.refresh_from_db()
        self.assertEqual(r.total_price, Decimal('27615.00'))
        self.assertIsNone(r.daily_rate)

    def test_hourly_discount_snapshot_stays_unchanged(self):
        r = Rental.objects.create(user=self.user, car=self.car, start_time=self.start, end_time=self.end,
            hourly_rate=390, total_price=Decimal('27615.90'), billed_hours=73, base_price=28470,
            discount_percent=3, discount_amount=Decimal('854.10'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('rentals:detail', args=[r.pk])).status_code, 200)
        r.refresh_from_db()
        self.assertEqual(r.total_price, Decimal('27615.90'))
        self.assertIsNone(r.daily_rate)

    def test_no_pickup_after_end(self):
        r = book(self.user, self.car.pk, self.start, self.end)
        with patch('django.utils.timezone.now', return_value=self.end):
            with self.assertRaisesMessage(ValidationError, 'закончился'):
                change_status(self.staff, r.pk, Rental.Status.ACTIVE)
        r.refresh_from_db()
        self.assertEqual(r.status, Rental.Status.BOOKED)
        self.assertEqual(r.logs.count(), 1)

    def test_rollback_on_log_failure(self):
        with patch.object(StatusLog.objects, 'create', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                book(self.user, self.car.pk, self.start, self.end)
        self.assertFalse(Rental.objects.exists())

    def test_admin_has_both_rates_and_readonly_snapshot(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('admin:rentals_car_change', args=[self.car.pk]))
        self.assertContains(response, 'name="price_per_day"')
        r = book(self.user, self.car.pk, self.start, self.end)
        response = self.client.get(reverse('admin:rentals_rental_change', args=[r.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="daily_rate"')

    def test_negative_day_rate_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Car.objects.filter(pk=self.car.pk).update(price_per_day=-1)

    def test_confirmation_preview_does_not_create_rental(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('rentals:book', args=[self.car.pk]), {
            'start_time': self.start.isoformat(), 'end_time': self.end.isoformat(), 'action': 'preview',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['quote']['total'], Decimal('7653.30'))
        self.assertFalse(Rental.objects.exists())
