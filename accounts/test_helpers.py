"""Только тестовые данные. Не используется для подтверждения реальных клиентов."""
from datetime import date
from .models import ClientProfile


def approved_client(user):
    profile, _ = ClientProfile.objects.update_or_create(user=user, defaults={
        'full_name': 'Тестовый Клиент', 'email': 'test@example.com', 'phone': '+79991112233', 'license_number': '1234567890',
        'license_issued': date(2020, 1, 1), 'license_expires': date(2099, 1, 1),
        'passport_image': 'test/passport.pdf', 'document_front': 'test/front.pdf', 'document_back': 'test/back.pdf',
        'status': ClientProfile.Status.APPROVED,
    })
    return profile
