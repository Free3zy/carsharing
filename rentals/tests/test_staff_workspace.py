from accounts.test_helpers import approved_client
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from rentals.access import STAFF_GROUP
from rentals.models import Car, ContactRequest, Maintenance, Rental, StatusLog
from rentals.services import book


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class StaffWorkspaceTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.customer = users.objects.create_user('customer', password='Test-pass-4826')
        self.other = users.objects.create_user('other', password='Test-pass-4826')
        approved_client(self.customer)
        approved_client(self.other)
        self.employee = users.objects.create_user('employee', password='Test-pass-4826')
        self.admin = users.objects.create_superuser('admin', password='Test-pass-4826')
        call_command('setup_staff_group', username='employee', stdout=StringIO())
        self.employee.refresh_from_db()
        self.car = Car.objects.create(brand='Kia', model='Rio', license_plate='TEST123',
                                      price_per_hour=Decimal('450'), price_per_day=Decimal('3000'))
        self.start = timezone.now() + timedelta(days=2)
        self.rental = book(self.customer, self.car.pk, self.start, self.start + timedelta(hours=2))
        self.contact = ContactRequest.objects.create(name='Guest', phone='+79991112233', comment='Need a car')

    def url(self, name, *args):
        return reverse('rentals:staff_' + name, args=args)

    def login_employee(self):
        self.client.force_login(self.employee)

    def test_anonymous_cannot_read_any_staff_section(self):
        for name in ('dashboard', 'rentals', 'contacts', 'maintenance', 'maintenance_add'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name)).status_code, 302)

    def test_customer_cannot_read_or_change_staff_data(self):
        self.client.force_login(self.customer)
        for name in ('dashboard', 'rentals', 'contacts', 'maintenance', 'maintenance_add'):
            self.assertEqual(self.client.get(self.url(name)).status_code, 403)
        self.assertEqual(self.client.post(self.url('rental_action', self.rental.pk), {'action': 'cancel'}).status_code, 403)
        self.assertEqual(self.client.post(self.url('contact_action', self.contact.pk), {'status': 'processed'}).status_code, 403)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'booked')

    def test_staff_flag_without_group_is_not_enough(self):
        self.other.is_staff = True
        self.other.user_permissions.add(Permission.objects.get(codename='view_rental', content_type__app_label='rentals'))
        self.other.save()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('rentals')).status_code, 403)

    def test_group_without_staff_flag_is_not_enough(self):
        self.employee.is_staff = False
        self.employee.save()
        self.login_employee()
        self.assertEqual(self.client.get(self.url('dashboard')).status_code, 403)

    def test_employee_can_render_every_work_page(self):
        self.login_employee()
        for name in ('dashboard', 'rentals', 'contacts', 'maintenance', 'maintenance_add'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name)).status_code, 200)
        response = self.client.get(self.url('rental_detail', self.rental.pk))
        self.assertContains(response, 'Оформить' if self.rental.status == 'active' else 'Выдать автомобиль')
        self.assertContains(response, 'customer')

    def test_employee_login_opens_workspace_even_with_catalog_next(self):
        response = self.client.post(reverse('accounts:login'), {'username': 'employee', 'password': 'Test-pass-4826', 'next': '/'})
        self.assertRedirects(response, self.url('dashboard'), fetch_redirect_response=False)

    def test_admin_login_opens_admin(self):
        response = self.client.post(reverse('accounts:login'), {'username': 'admin', 'password': 'Test-pass-4826'})
        self.assertRedirects(response, reverse('admin:index'), fetch_redirect_response=False)

    def test_employee_cannot_enter_django_admin(self):
        self.login_employee()
        response = self.client.get(reverse('admin:index'))
        self.assertEqual(response.status_code, 302)
        response = self.client.get(reverse('admin:rentals_car_changelist'))
        self.assertNotEqual(response.status_code, 200)

    def test_employee_group_has_no_price_or_user_management_permissions(self):
        self.assertFalse(self.employee.has_perm('rentals.change_car'))
        self.assertFalse(self.employee.has_perm('auth.change_user'))
        self.assertFalse(self.employee.has_perm('rentals.delete_rental'))
        self.assertFalse(self.employee.has_perm('rentals.change_statuslog'))

    def test_revoked_permission_is_checked_on_post(self):
        group = Group.objects.get(name=STAFF_GROUP)
        group.permissions.remove(Permission.objects.get(codename='change_rental', content_type__app_label='rentals'))
        self.login_employee()
        self.assertEqual(self.client.post(self.url('rental_action', self.rental.pk), {'action': 'cancel'}).status_code, 403)
        self.assertEqual(self.client.get(self.url('rentals')).status_code, 200)

    def test_staff_actions_require_post(self):
        self.login_employee()
        self.assertEqual(self.client.get(self.url('rental_action', self.rental.pk)).status_code, 405)
        self.assertEqual(self.client.get(self.url('contact_action', self.contact.pk)).status_code, 405)

    def test_staff_actions_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.employee)
        self.assertEqual(client.post(self.url('rental_action', self.rental.pk), {'action': 'cancel'}).status_code, 403)
        self.assertEqual(client.post(self.url('contact_action', self.contact.pk), {'status': 'processed'}).status_code, 403)
        self.assertEqual(client.post(self.url('maintenance_add'), {}).status_code, 403)

    def test_early_issue_is_rejected_without_changing_history(self):
        self.login_employee()
        self.client.post(self.url('rental_action', self.rental.pk), {'action': 'issue'})
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'booked')
        self.assertEqual(self.rental.logs.count(), 1)

    def test_issue_and_return_use_service_and_record_actor(self):
        self.login_employee()
        with patch('rentals.services.timezone.now', return_value=self.start + timedelta(minutes=5)):
            self.client.post(self.url('rental_action', self.rental.pk), {'action': 'issue'})
            self.rental.refresh_from_db()
            self.assertEqual(self.rental.status, 'active')
            self.client.post(self.url('rental_action', self.rental.pk), {'action': 'receive'})
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'completed')
        self.assertEqual(list(self.rental.logs.values_list('changed_by_id', flat=True)),
                         [self.customer.pk, self.employee.pk, self.employee.pk])

    def test_cancel_preserves_snapshot_and_repeated_cancel_has_no_log(self):
        self.login_employee()
        payload = {'action': 'cancel', 'total_price': '1', 'car': '999', 'user': self.employee.pk}
        self.client.post(self.url('rental_action', self.rental.pk), payload)
        self.client.post(self.url('rental_action', self.rental.pk), payload)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'cancelled')
        self.assertEqual(self.rental.total_price, Decimal('900'))
        self.assertEqual(self.rental.user_id, self.customer.pk)
        self.assertEqual(self.rental.logs.count(), 2)

    def test_unknown_rental_action_does_not_write(self):
        self.login_employee()
        self.client.post(self.url('rental_action', self.rental.pk), {'action': 'delete'})
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'booked')

    def test_contact_status_does_not_create_rental_or_change_content(self):
        self.login_employee()
        self.client.post(self.url('contact_action', self.contact.pk), {
            'status': 'in_progress', 'previous_status': 'new', 'name': 'Changed', 'phone': '000'})
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.status, 'in_progress')
        self.assertEqual(self.contact.name, 'Guest')
        self.assertEqual(Rental.objects.count(), 1)

    def test_invalid_or_stale_contact_status_is_rejected(self):
        self.login_employee()
        for status, previous in [('unknown', 'new'), ('processed', 'in_progress')]:
            self.client.post(self.url('contact_action', self.contact.pk), {'status': status, 'previous_status': previous})
            self.contact.refresh_from_db()
            self.assertEqual(self.contact.status, 'new')

    def maintenance_data(self, start=None):
        start = start or self.start + timedelta(days=2)
        return {'car': self.car.pk, 'start_time': timezone.localtime(start).strftime('%Y-%m-%dT%H:%M'),
                'end_time': timezone.localtime(start + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M'), 'description': 'Inspection'}

    def test_maintenance_creation_and_cancellation(self):
        self.login_employee()
        self.client.post(self.url('maintenance_add'), self.maintenance_data())
        item = Maintenance.objects.get()
        self.assertEqual(self.client.get(self.url('maintenance_cancel', item.pk)).status_code, 405)
        self.client.post(self.url('maintenance_cancel', item.pk))
        item.refresh_from_db()
        self.assertTrue(item.is_cancelled)
        self.assertEqual(Rental.objects.count(), 1)

    def test_maintenance_cannot_overlap_rental_or_other_maintenance(self):
        self.login_employee()
        response = self.client.post(self.url('maintenance_add'), self.maintenance_data(self.start))
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(Maintenance.objects.count(), 0)
        self.client.post(self.url('maintenance_add'), self.maintenance_data())
        response = self.client.post(self.url('maintenance_add'), self.maintenance_data())
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(Maintenance.objects.count(), 1)

    def test_customer_history_and_filter_never_show_other_user(self):
        other_car = Car.objects.create(brand='Hidden', model='Secret', license_plate='SECRET', price_per_hour=400)
        book(self.other, other_car.pk, self.start, self.start + timedelta(hours=2))
        self.client.force_login(self.customer)
        response = self.client.get(reverse('rentals:mine'))
        self.assertContains(response, 'Kia')
        self.assertNotContains(response, 'Secret')
        self.assertContains(self.client.get(reverse('rentals:detail', args=[self.rental.pk])), 'История аренды')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('rentals:detail', args=[self.rental.pk])).status_code, 404)

    def test_pagination_preserves_filter_and_handles_bad_page(self):
        self.login_employee()
        for i in range(12):
            ContactRequest.objects.create(name=f'Guest {i}', phone='123')
        response = self.client.get(self.url('contacts'), {'status': 'new'})
        self.assertEqual(len(response.context['page_obj']), 10)
        self.assertContains(response, 'status=new')
        self.assertContains(response, 'page=2')
        self.assertEqual(len(self.client.get(self.url('contacts'), {'page': 'invalid'}).context['page_obj']), 10)

    def test_setup_group_is_repeatable_and_does_not_grant_superuser(self):
        call_command('setup_staff_group', username='employee', stdout=StringIO())
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.is_superuser)
        self.assertEqual(Group.objects.filter(name=STAFF_GROUP).count(), 1)

    def test_missing_records_return_404(self):
        self.login_employee()
        self.assertEqual(self.client.get(self.url('rental_detail', 99999)).status_code, 404)
        self.assertEqual(self.client.post(self.url('rental_action', 99999), {'action': 'cancel'}).status_code, 404)
