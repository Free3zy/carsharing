from datetime import date, timedelta
from io import StringIO
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import ClientProfile, ClientReviewLog
from accounts.private_storage import PrivateDocumentStorage
from accounts.verification_forms import ClientProfileForm
from rentals.models import Car, Rental
from rentals.services import book, change_status


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ClientVerificationTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.user = users.objects.create_user('new-client', password='Pass!4826')
        self.other = users.objects.create_user('other-client')
        self.employee = users.objects.create_user('checker')
        self.admin = users.objects.create_superuser('administrator')
        call_command('setup_staff_group', username='checker', stdout=StringIO())
        self.employee.refresh_from_db()
        self.car = Car.objects.create(brand='Kia', model='Rio', license_plate='VERIFY-1', price_per_hour=450)
        self.start = (timezone.now() + timedelta(days=2)).replace(second=0, microsecond=0)
        self.end = self.start + timedelta(hours=2)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with override_settings(BASE_DIR=Path(self.temp.name)):
            storage = PrivateDocumentStorage()
        for name in ('document_front','document_back','passport_image'):
            patcher = patch.object(ClientProfile._meta.get_field(name), 'storage', storage)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(self.user)

    def pdf(self, name='license.pdf'):
        return SimpleUploadedFile(name, b'%PDF-1.4\nDemo license\n%%EOF', content_type='application/pdf')

    def data(self, **kwargs):
        profile = ClientProfile.objects.filter(user=self.user).first()
        result = {'full_name':'Тестовый Клиент', 'phone':'+7 (999) 111-22-33', 'email':'client@example.com',
                  'license_number':'1234567890','license_issued':'2020-01-01','license_expires':'2099-01-01',
                  'revision': profile.revision if profile else 0,
                  'passport_image':self.pdf('passport.pdf'), 'document_front':self.pdf('front.pdf'), 'document_back':self.pdf('back.pdf')}
        result.update(kwargs)
        return result

    def submit(self):
        response = self.client.post(reverse('accounts:profile'), self.data())
        self.assertEqual(response.status_code,302)
        return ClientProfile.objects.get(user=self.user)

    def decide(self, item, decision='approved', comment=''):
        self.client.force_login(self.employee)
        return self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                {'revision':item.revision,'decision':decision,'comment':comment,
                                 'license_number':item.license_number or '1234567890',
                                 'license_issued':item.license_issued or '2020-01-01',
                                 'license_expires':item.license_expires or '2099-01-01'})

    def approve(self):
        item = self.submit()
        self.assertEqual(self.decide(item).status_code,302)
        item.refresh_from_db()
        self.assertTrue(item.can_book)
        return item

    def test_guest_requires_login_for_profile_review_and_file(self):
        self.client.logout()
        for url in (reverse('accounts:profile'), reverse('accounts:client_checks'),
                    reverse('accounts:client_review',args=[1]), reverse('accounts:client_document',args=[1,'front'])):
            self.assertEqual(self.client.get(url).status_code,302)

    def test_new_account_cannot_book_through_service(self):
        with self.assertRaises(ValidationError):
            book(self.user,self.car.pk,self.start,self.end)
        self.assertEqual(Rental.objects.count(),0)

    def test_booking_redirect_preserves_car_and_dates(self):
        response = self.client.get(reverse('rentals:book',args=[self.car.pk]),
                                   {'start':self.start.isoformat(),'end':self.end.isoformat()})
        self.assertEqual(response.status_code,302)
        parts=urlsplit(response.url)
        self.assertEqual(parts.path,reverse('accounts:profile'))
        target=parse_qs(parts.query)['next'][0]
        self.assertEqual(urlsplit(target).path,reverse('rentals:book',args=[self.car.pk]))
        self.assertEqual(parse_qs(urlsplit(target).query)['start'][0],self.start.isoformat())

    def test_forged_booking_post_cannot_create_rental(self):
        response=self.client.post(reverse('rentals:book',args=[self.car.pk]),
            {'start_time':self.start.isoformat(),'end_time':self.end.isoformat(),'verified':True})
        self.assertEqual(response.status_code,302)
        self.assertFalse(Rental.objects.exists())

    def test_unverified_client_can_calculate_public_price(self):
        response=self.client.get(reverse('rentals:car_detail',args=[self.car.pk]),
                                 {'start':self.start.isoformat(),'end':self.end.isoformat()})
        self.assertEqual(response.status_code,200)
        self.assertIsNotNone(response.context['quote'])
        self.assertContains(response,'Подтвердить данные')

    def test_new_profile_is_draft(self):
        response=self.client.get(reverse('accounts:profile'))
        self.assertEqual(response.status_code,200)
        self.assertEqual(ClientProfile.objects.get(user=self.user).status,'draft')

    def test_submission_always_assigns_owner_and_pending_status(self):
        data=self.data(user=self.other.pk,status='approved',reviewed_by=self.user.pk)
        self.client.post(reverse('accounts:profile'),data)
        item=ClientProfile.objects.get()
        self.assertEqual(item.user_id,self.user.pk)
        self.assertEqual(item.status,'pending')
        self.assertIsNone(item.reviewed_by_id)
        self.assertEqual(item.phone,'+79991112233')
        self.assertEqual(item.checks.count(),1)

    def test_required_fields_and_bad_dates_are_rejected(self):
        for changes in ({'full_name':'Иван'}, {'phone':'abc'}, {'email':'invalid'}, {'email':''}):
            response=self.client.post(reverse('accounts:profile'),self.data(**changes))
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.context['form'].errors)
            self.assertFalse(ClientProfile.objects.get(user=self.user).can_book)

    def test_missing_and_disguised_documents_are_rejected(self):
        response=self.client.post(reverse('accounts:profile'),self.data(document_front='',document_back=''))
        self.assertTrue(response.context['form'].errors)
        response=self.client.post(reverse('accounts:profile'),self.data(document_front=SimpleUploadedFile('file.pdf',b'<script>bad</script>')))
        self.assertIn('document_front',response.context['form'].errors)

    def test_empty_and_oversized_documents_are_rejected(self):
        for content in (b'',b'%PDF-1.4\n'+b'x'*(5*1024*1024)+b'%%EOF'):
            response=self.client.post(reverse('accounts:profile'),self.data(document_front=SimpleUploadedFile('x.pdf',content)))
            self.assertIn('document_front',response.context['form'].errors)

    def test_approval_allows_booking_and_writes_log(self):
        item=self.approve()
        rental=book(self.user,self.car.pk,self.start,self.end)
        self.assertEqual(rental.user,self.user)
        self.assertEqual(item.reviewed_by_id,self.employee.pk)
        self.assertEqual(list(item.checks.order_by('pk').values_list('status',flat=True)),['pending','approved'])

    def test_rejection_requires_reason(self):
        item=self.submit()
        response=self.decide(item,'rejected')
        self.assertEqual(response.status_code,200)
        item.refresh_from_db()
        self.assertEqual(item.status,'pending')
        self.assertIn('comment',response.context['form'].errors)

    def test_rejection_reason_visible_to_customer(self):
        item=self.submit()
        self.decide(item,'rejected','Нечитаемое фото')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('accounts:profile')),'Нечитаемое фото')
        with self.assertRaises(ValidationError):book(self.user,self.car.pk,self.start,self.end)

    def test_customer_cannot_review_or_read_review_queue(self):
        item=self.submit()
        self.assertEqual(self.client.get(reverse('accounts:client_checks')).status_code,403)
        self.assertEqual(self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                         {'revision':item.revision,'decision':'approved'}).status_code,403)

    def test_permission_is_required_besides_staff_group(self):
        item=self.submit()
        group=Group.objects.get(name='Сотрудники проката')
        group.permissions.remove(Permission.objects.get(content_type__app_label='accounts',codename='change_clientprofile'))
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(reverse('accounts:client_checks')).status_code,200)
        self.assertEqual(self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                         {'revision':item.revision,'decision':'approved'}).status_code,403)

    def test_staff_cannot_approve_self(self):
        item=self.submit()
        self.user.is_staff=True;self.user.save()
        self.user.groups.add(Group.objects.get(name='Сотрудники проката'))
        response=self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                  {'revision':item.revision,'decision':'approved'})
        self.assertEqual(response.status_code,200)
        item.refresh_from_db();self.assertEqual(item.status,'pending')

    def test_files_are_private_and_download_only(self):
        item=self.submit()
        url=reverse('accounts:client_document',args=[item.pk,'front'])
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        self.assertIn('attachment',response['Content-Disposition'])
        self.assertEqual(response['X-Content-Type-Options'],'nosniff')
        self.assertIn('no-store',response['Cache-Control'])
        b''.join(response.streaming_content)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code,403)
        self.client.force_login(self.employee)
        response=self.client.get(url);self.assertEqual(response.status_code,200);b''.join(response.streaming_content)
        with self.assertRaises(ValueError):_=item.document_front.url
        self.assertEqual(self.client.get('/media/'+item.document_front.name).status_code,404)

    def test_missing_file_returns_404(self):
        item=self.submit()
        item.document_front.storage.delete(item.document_front.name)
        self.assertEqual(self.client.get(reverse('accounts:client_document',args=[item.pk,'front'])).status_code,404)
        response=self.decide(item)
        self.assertEqual(response.status_code,200)
        item.refresh_from_db();self.assertEqual(item.status,'pending')

    def test_editing_approved_data_resets_approval_without_changing_old_rental(self):
        item=self.approve()
        rental=book(self.user,self.car.pk,self.start,self.end)
        self.client.force_login(self.user)
        data=self.data(phone='+79992223344')
        del data['document_front'];del data['document_back'];del data['passport_image']
        self.client.post(reverse('accounts:profile'),data)
        item.refresh_from_db()
        self.assertEqual(item.status,'pending')
        self.assertIsNone(item.reviewed_by_id)
        rental.refresh_from_db();self.assertEqual(rental.total_price,900)
        with self.assertRaises(ValidationError):book(self.user,self.car.pk,self.end,self.end+timedelta(hours=1))

    def test_unchanged_approved_data_does_not_reset_approval(self):
        item=self.approve()
        self.client.force_login(self.user)
        data=self.data();del data['document_front'];del data['document_back'];del data['passport_image']
        self.client.post(reverse('accounts:profile'),data)
        item.refresh_from_db();self.assertEqual(item.status,'approved')

    def test_stale_customer_form_and_stale_review_are_rejected(self):
        item=self.submit();old_revision=item.revision
        self.client.post(reverse('accounts:profile'),self.data(phone='+79992223344'))
        self.client.force_login(self.employee)
        response=self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                  {'revision':old_revision,'decision':'approved'})
        self.assertEqual(response.status_code,200)
        item.refresh_from_db();self.assertEqual(item.status,'pending')
        self.client.force_login(self.user)
        response=self.client.post(reverse('accounts:profile'),self.data(revision=old_revision))
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.context['form'].non_field_errors())

    def test_booking_depends_on_manual_approval_not_legacy_date_fields(self):
        item=self.approve()
        item.license_number='';item.license_issued=None;item.license_expires=None;item.save()
        self.assertTrue(item.can_book)
        self.assertEqual(book(self.user,self.car.pk,self.start,self.end).status,'booked')

    def test_unverified_existing_booking_cannot_be_issued_but_can_be_cancelled(self):
        item=self.approve()
        rental=book(self.user,self.car.pk,self.start,self.end)
        item.status='pending';item.save()
        with patch('django.utils.timezone.now',return_value=self.start):
            with self.assertRaises(ValidationError):change_status(self.employee,rental.pk,'active')
        change_status(self.employee,rental.pk,'cancelled')
        rental.refresh_from_db();self.assertEqual(rental.status,'cancelled')

    def test_external_next_is_not_rendered_as_continue_target(self):
        self.approve();self.client.force_login(self.user)
        response=self.client.get(reverse('accounts:profile'),{'next':'https://evil.example/'})
        self.assertEqual(response.context['next'],'')
        self.assertNotContains(response,'https://evil.example/')

    def test_csrf_is_required_for_submission_and_review(self):
        item=self.submit();client=Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('accounts:profile'),self.data()).status_code,403)
        client.force_login(self.employee)
        self.assertEqual(client.post(reverse('accounts:client_review',args=[item.pk]),
                                     {'revision':item.revision,'decision':'approved'}).status_code,403)

    def test_review_list_and_profile_render_without_cache(self):
        item=self.submit();self.client.force_login(self.employee)
        self.assertContains(self.client.get(reverse('accounts:client_checks')),'Тестовый Клиент')
        response=self.client.get(reverse('accounts:client_review',args=[item.pk]))
        self.assertContains(response,'Сохранить решение')
        self.assertIn('no-store',response['Cache-Control'])
        self.assertNotContains(response,item.document_front.name)

    def test_unknown_decision_is_rejected(self):
        item=self.submit();response=self.decide(item,'anything')
        self.assertEqual(response.status_code,200)
        item.refresh_from_db();self.assertEqual(item.status,'pending')

    def test_repeat_approval_does_not_duplicate_log(self):
        item=self.approve()
        count=item.checks.count()
        response=self.decide(item)
        self.assertEqual(response.status_code,200)
        self.assertEqual(item.checks.count(),count)

    def test_employee_can_revoke_approval_with_reason(self):
        item=self.approve()
        self.assertEqual(self.decide(item,'rejected','Требуется уточнение данных').status_code,302)
        item.refresh_from_db()
        self.assertFalse(item.can_book)
        self.assertEqual(item.status,'rejected')
        self.assertEqual(item.checks.count(),3)
        with self.assertRaises(ValidationError):book(self.user,self.car.pk,self.start,self.end)

    def test_replaced_files_are_deleted_after_commit_and_new_files_remain(self):
        item=self.submit()
        previous=item.document_front.name
        storage=item.document_front.storage
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('accounts:profile'),self.data(phone='+79993334455'))
        item.refresh_from_db()
        self.assertNotEqual(item.document_front.name,previous)
        self.assertFalse(storage.exists(previous))
        self.assertTrue(storage.exists(item.document_front.name))

    def test_manual_decline_of_expired_document_is_recorded(self):
        item=self.submit()
        self.assertEqual(self.decide(item,'rejected','Истёк срок действия удостоверения').status_code,302)
        item.refresh_from_db()
        self.assertFalse(item.can_book)
        self.assertEqual(item.review_comment,'Истёк срок действия удостоверения')

    def test_review_failure_rolls_back_decision(self):
        item=self.submit()
        with patch('accounts.verification_views.ClientReviewLog.objects.create',side_effect=RuntimeError('log failed')):
            with self.assertRaises(RuntimeError):self.decide(item)
        item.refresh_from_db()
        self.assertEqual(item.status,'pending')
        self.assertIsNone(item.reviewed_by_id)

    def test_active_car_can_be_returned_after_profile_is_revoked(self):
        item=self.approve()
        rental=book(self.user,self.car.pk,self.start,self.end)
        with patch('django.utils.timezone.now',return_value=self.start):
            change_status(self.employee,rental.pk,'active')
        self.decide(item,'rejected','Проверка уточняется')
        change_status(self.employee,rental.pk,'completed')
        rental.refresh_from_db()
        self.assertEqual(rental.status,'completed')

    def test_only_front_is_required_and_back_input_is_absent(self):
        data=self.data();del data['document_back']
        response=self.client.post(reverse('accounts:profile'),data)
        self.assertEqual(response.status_code,302)
        item=ClientProfile.objects.get(user=self.user)
        self.assertFalse(item.document_back)
        response=self.client.get(reverse('accounts:profile'))
        self.assertNotContains(response,'name="document_back"')
        self.assertNotContains(response,'Скачать обратную сторону')
        self.assertEqual(self.decide(item).status_code,302)
        item.refresh_from_db()
        self.assertTrue(item.can_book)
        self.assertEqual(book(self.user,self.car.pk,self.start,self.end).status,'booked')

    def test_existing_back_file_is_preserved_when_profile_is_updated(self):
        item=ClientProfile.objects.create(user=self.user,document_back='legacy/back.pdf')
        data=self.data();del data['document_back']
        self.client.post(reverse('accounts:profile'),data)
        item.refresh_from_db()
        self.assertEqual(item.document_back.name,'legacy/back.pdf')

    def test_front_still_required_if_back_is_present(self):
        data=self.data();del data['document_front']
        response=self.client.post(reverse('accounts:profile'),data)
        self.assertEqual(response.status_code,200)
        self.assertIn('document_front',response.context['form'].errors)

    def test_customer_form_only_has_contact_fields_and_front_upload(self):
        response=self.client.get(reverse('accounts:profile'))
        self.assertEqual(set(response.context['form'].fields), {'revision','full_name','phone','email','document_front','passport_image'})
        for name in ('license_number','license_issued','license_expires','document_back'):
            self.assertNotContains(response,'name="'+name+'"')

    def test_customer_cannot_set_license_data_through_hidden_post_fields(self):
        self.client.post(reverse('accounts:profile'),self.data(license_number='9999999999',license_expires='2099-12-31'))
        item=ClientProfile.objects.get(user=self.user)
        self.assertEqual(item.license_number,'')
        self.assertIsNone(item.license_expires)
        self.assertEqual(item.email,'client@example.com')

    def test_employee_sees_only_decision_and_optional_comment(self):
        item=self.submit();self.client.force_login(self.employee)
        response=self.client.get(reverse('accounts:client_review',args=[item.pk]))
        self.assertEqual(set(response.context['form'].fields),{'revision','decision','comment'})
        for name in ('license_number','license_issued','license_expires'):
            self.assertNotContains(response,'name="'+name+'"')
        response=self.client.post(reverse('accounts:client_review',args=[item.pk]),
                                  {'revision':item.revision,'decision':'approved','comment':''})
        self.assertEqual(response.status_code,302)
        item.refresh_from_db();self.assertTrue(item.can_book)

    def test_decline_with_only_spaces_is_rejected(self):
        item=self.submit();response=self.decide(item,'rejected','   ')
        self.assertEqual(response.status_code,200)
        self.assertIn('comment',response.context['form'].errors)
        item.refresh_from_db();self.assertEqual(item.status,'pending')

    def test_new_front_file_discards_old_license_details(self):
        item=self.approve();self.client.force_login(self.user)
        self.client.post(reverse('accounts:profile'),self.data())
        item.refresh_from_db()
        self.assertEqual(item.status,'pending')
        self.assertEqual(item.license_number,'')
        self.assertIsNone(item.license_expires)

    def test_decline_needs_only_reason_not_number_or_dates(self):
        item=self.submit();self.client.force_login(self.employee)
        response=self.client.post(reverse('accounts:client_review',args=[item.pk]),
            {'revision':item.revision,'decision':'rejected','comment':'Не читается документ',
             'license_issued':'not-a-date'})
        self.assertEqual(response.status_code,302)
        item.refresh_from_db();self.assertEqual(item.status,'rejected')

    def test_passport_is_required_for_new_submission(self):
        data=self.data();del data['passport_image']
        response=self.client.post(reverse('accounts:profile'),data)
        self.assertEqual(response.status_code,200)
        self.assertIn('passport_image',response.context['form'].errors)

    def test_bad_passport_format_and_size_are_rejected(self):
        for payload in (b'<script>bad</script>', b'%PDF-1.4\n'+b'x'*(5*1024*1024)+b'%%EOF'):
            data=self.data(passport_image=SimpleUploadedFile('passport.pdf',payload))
            response=self.client.post(reverse('accounts:profile'),data)
            self.assertIn('passport_image',response.context['form'].errors)

    def test_passport_download_is_private_and_attachment(self):
        item=self.submit();url=reverse('accounts:client_document',args=[item.pk,'passport'])
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        self.assertIn('passport.pdf',response['Content-Disposition'])
        self.assertIn('no-store',response['Cache-Control'])
        b''.join(response.streaming_content)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code,403)
        self.client.force_login(self.employee)
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        b''.join(response.streaming_content)
        with self.assertRaises(ValueError):_=item.passport_image.url
        self.assertEqual(self.client.get('/media/'+item.passport_image.name).status_code,404)

    def test_deleted_passport_blocks_approval(self):
        item=self.submit()
        item.passport_image.storage.delete(item.passport_image.name)
        self.assertEqual(self.decide(item).status_code,200)
        item.refresh_from_db();self.assertEqual(item.status,'pending')

    def test_old_approved_profile_without_passport_cannot_book(self):
        item=self.approve()
        item.passport_image='';item.save()
        self.assertFalse(item.can_book)
        with self.assertRaises(ValidationError):book(self.user,self.car.pk,self.start,self.end)

    def test_changing_only_passport_requires_reverification(self):
        item=self.approve();self.client.force_login(self.user)
        data=self.data();del data['document_front'];del data['document_back']
        self.client.post(reverse('accounts:profile'),data)
        item.refresh_from_db();self.assertEqual(item.status,'pending')
        self.assertEqual(item.license_number,'')
        with self.assertRaises(ValidationError):book(self.user,self.car.pk,self.start,self.end)

    def test_client_and_employee_see_both_documents_without_back_field(self):
        item=self.submit()
        response=self.client.get(reverse('accounts:profile'))
        self.assertContains(response,'name="passport_image"')
        self.assertNotContains(response,'name="document_back"')
        self.assertNotContains(response,'name="license_number"')
        self.client.force_login(self.employee)
        response=self.client.get(reverse('accounts:client_review',args=[item.pk]))
        self.assertContains(response,reverse('accounts:client_document',args=[item.pk,'passport']))
        self.assertContains(response,reverse('accounts:client_document',args=[item.pk,'front']))

    def test_replaced_passport_is_cleaned_up_after_commit(self):
        item=self.submit();old=item.passport_image.name;storage=item.passport_image.storage
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('accounts:profile'),self.data())
        item.refresh_from_db()
        self.assertNotEqual(item.passport_image.name,old)
        self.assertFalse(storage.exists(old))
        self.assertTrue(storage.exists(item.passport_image.name))

    def test_removed_license_fields_cannot_be_written_by_review_post(self):
        item=self.submit();self.client.force_login(self.employee)
        self.client.post(reverse('accounts:client_review',args=[item.pk]),
            {'revision':item.revision,'decision':'approved','license_number':'9999999999',
             'license_issued':'2020-01-01','license_expires':'2099-01-01'})
        item.refresh_from_db()
        self.assertEqual(item.status,'approved')
        self.assertEqual(item.license_number,'')
        self.assertIsNone(item.license_expires)
