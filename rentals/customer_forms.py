import re

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import ContactRequest
from .pricing import check_duration


class CarPeriodForm(forms.Form):
    start = forms.DateTimeField(
        label="Взять",
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={
                "type": "datetime-local",
                "class": "form-control",
            },
        ),
    )
    end = forms.DateTimeField(
        label="Вернуть",
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={
                "type": "datetime-local",
                "class": "form-control",
            },
        ),
    )

    def clean(self):
        data = super().clean()

        start = data.get("start")
        end = data.get("end")

        if not start or not end:
            return data

        if start < timezone.now():
            self.add_error(
                "start",
                "Начало аренды не может быть в прошлом.",
            )

        try:
            check_duration(start, end)
        except ValidationError as error:
            self.add_error("end", error)

        return data


class ContactRequestForm(forms.ModelForm):
    website = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    class Meta:
        model = ContactRequest
        fields = [
            "name",
            "phone",
            "comment",
        ]
        labels = {
            "name": "Ваше имя",
            "phone": "Телефон",
            "comment": "Ваши пожелания",
        }
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "autocomplete": "name",
                    "placeholder": "Как к вам обращаться",
                }
            ),
            "phone": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "type": "tel",
                    "autocomplete": "tel",
                    "placeholder": "+7 (999) 123-45-67",
                }
            ),
            "comment": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": (
                        "Расскажите, какой автомобиль нужен "
                        "и для какой поездки."
                    ),
                }
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()

        if len(name) < 2:
            raise ValidationError(
                "Укажите имя длиной не менее двух символов."
            )

        return name

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()

        if not re.fullmatch(r"\+?[0-9()\s-]+", phone):
            raise ValidationError(
                "Укажите телефон цифрами. "
                "Разрешены пробелы, скобки, дефис и знак + в начале."
            )

        digits = re.sub(r"[^0-9]", "", phone)

        if not 10 <= len(digits) <= 15:
            raise ValidationError(
                "Номер телефона должен содержать от 10 до 15 цифр."
            )

        prefix = "+" if phone.startswith("+") else ""
        return prefix + digits

    def clean_website(self):
        value = self.cleaned_data.get("website", "")

        if value:
            raise ValidationError(
                "Не удалось отправить форму."
            )

        return value