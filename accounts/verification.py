from django.core.exceptions import ValidationError
from .models import ClientProfile


def require_verified_client(user, end=None):
    """Дата окончания оставлена в сигнатуре для совместимости сервиса.

    Проверка срока документа теперь ручная, без ввода даты в приложение.
    """
    profile = ClientProfile.objects.filter(user=user).first()
    if not user.is_active or profile is None or not profile.can_book:
        raise ValidationError("Для бронирования подтвердите данные в разделе «Мои данные».")
    return profile


def client_context(request):
    profile = None
    if request.user.is_authenticated:
        profile = ClientProfile.objects.filter(user=request.user).first()
    return {"client_check": profile, "client_booking_ready": bool(profile and profile.can_book)}
