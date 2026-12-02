from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rentals.access import STAFF_GROUP, STAFF_PERMISSIONS


class Command(BaseCommand):
    help = "Создаёт рабочую группу; --username назначает её существующему пользователю."

    def add_arguments(self, parser):
        parser.add_argument("--username")

    @transaction.atomic
    def handle(self, *args, **options):
        permissions = Permission.objects.filter(
            content_type__app_label="rentals", codename__in=STAFF_PERMISSIONS)
        if permissions.count() != len(STAFF_PERMISSIONS):
            raise CommandError("Сначала выполните python manage.py migrate")
        group, _ = Group.objects.get_or_create(name=STAFF_GROUP)
        client_permissions = Permission.objects.filter(
            content_type__app_label="accounts", codename__in=("view_clientprofile", "change_clientprofile"))
        if client_permissions.count() != 2:
            raise CommandError("Сначала выполните python manage.py migrate")
        group.permissions.set(list(permissions) + list(client_permissions))
        if options["username"]:
            try:
                user = get_user_model().objects.get(username=options["username"])
            except get_user_model().DoesNotExist:
                raise CommandError("Такой пользователь не найден. Сначала создайте учётную запись.")
            if user.is_superuser:
                raise CommandError("Суперпользователь уже имеет полный доступ.")
            user.is_staff = True
            user.save(update_fields=["is_staff"])
            user.groups.add(group)
            self.stdout.write(self.style.SUCCESS(f"Назначена роль сотрудника: {user.username}"))
        self.stdout.write(self.style.SUCCESS("Группа сотрудников настроена. Пароли и аренды не изменены."))
