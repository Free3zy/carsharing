"""Роли сайта: группа сотрудника плюс разрешения на каждую операцию."""
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

STAFF_GROUP = "Сотрудники проката"
STAFF_PERMISSIONS = (
    "view_car", "view_rental", "change_rental", "view_statuslog",
    "view_contactrequest", "change_contactrequest", "view_maintenance",
    "add_maintenance", "change_maintenance",
)


def is_employee(user):
    return bool(user.is_authenticated and user.is_active and user.is_staff
                and user.groups.filter(name=STAFF_GROUP).exists())


def role_context(request):
    return {"is_employee": is_employee(request.user)}


def operator_required(*permissions):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = request.user
            if not user.is_active or not (user.is_superuser or is_employee(user)):
                raise PermissionDenied
            if not user.has_perms(["rentals." + code for code in permissions]):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
