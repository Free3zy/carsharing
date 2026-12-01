from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.urls.append(dict(attrs).get('href', ''))


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AuthReturnTests(TestCase):
    password = 'RoadTrip!4826_qa'
    target = '/cars/2/book/?start=2030-12-10T10%3A00&end=2030-12-13T11%3A00'

    def test_login_link_to_registration_keeps_car_and_dates(self):
        response = self.client.get(reverse('accounts:login'), {'next': self.target})
        self.assertEqual(response.status_code, 200)
        links = Links(response.content.decode()).urls
        candidates = [u for u in links if urlsplit(u).path == reverse('accounts:register')]
        self.assertTrue(any(parse_qs(urlsplit(u).query).get('next') == [self.target] for u in candidates))

    def test_registration_link_to_login_keeps_car_and_dates(self):
        response = self.client.get(reverse('accounts:register'), {'next': self.target})
        self.assertEqual(response.status_code, 200)
        links = Links(response.content.decode()).urls
        candidates = [u for u in links if urlsplit(u).path == reverse('accounts:login')]
        self.assertTrue(any(parse_qs(urlsplit(u).query).get('next') == [self.target] for u in candidates))

    def test_login_returns_to_booking(self):
        get_user_model().objects.create_user('route-user', password=self.password)
        response = self.client.post(reverse('accounts:login'), {
            'username': 'route-user', 'password': self.password, 'next': self.target,
        })
        self.assertRedirects(response, self.target, fetch_redirect_response=False)
        self.assertIn('_auth_user_id', self.client.session)

    def test_registration_logs_in_and_returns_to_booking(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'new-route-user', 'password1': self.password,
            'password2': self.password, 'next': self.target,
        })
        self.assertRedirects(response, self.target, fetch_redirect_response=False)
        self.assertIn('_auth_user_id', self.client.session)
        user = get_user_model().objects.get(username='new-route-user')
        self.assertTrue(user.check_password(self.password))
        self.assertFalse(user.is_staff)

    def test_wrong_password_renders_error_without_logging_in(self):
        get_user_model().objects.create_user('route-user', password=self.password)
        response = self.client.post(reverse('accounts:login'), {
            'username': 'route-user', 'password': 'wrong', 'next': self.target,
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertContains(response, 'role="alert"')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(response.context['next'], self.target)

    def test_password_mismatch_preserves_next_and_does_not_create_user(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'new-route-user', 'password1': self.password,
            'password2': 'DifferentPass!8492', 'next': self.target,
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('password2', response.context['form'].errors)
        self.assertContains(response, 'role="alert"')
        self.assertFalse(get_user_model().objects.filter(username='new-route-user').exists())
        self.assertEqual(response.context['next'], self.target)

    def test_external_next_is_rejected_after_registration(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'new-route-user', 'password1': self.password,
            'password2': self.password, 'next': 'https://example.invalid/',
        })
        self.assertRedirects(response, reverse('rentals:fleet'), fetch_redirect_response=False)

    def test_external_next_is_rejected_after_login(self):
        get_user_model().objects.create_user('route-user', password=self.password)
        response = self.client.post(reverse('accounts:login'), {
            'username': 'route-user', 'password': self.password, 'next': 'https://example.invalid/',
        })
        self.assertRedirects(response, reverse('rentals:fleet'), fetch_redirect_response=False)
