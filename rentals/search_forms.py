from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import Car
from .pricing import check_duration
from django.core.exceptions import ValidationError


class FleetSearchForm(forms.Form):
    start = forms.DateTimeField(
        label="Взять",
        required=False,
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
        required=False,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={
                "type": "datetime-local",
                "class": "form-control",
            },
        ),
    )
    car_class = forms.ChoiceField(
        label="Класс автомобиля",
        required=False,
        choices=[("", "Любой класс"), *Car.CarClass.choices],
        widget=forms.Select(
            attrs={"class": "form-select"}
        ),
    )
    brand = forms.ChoiceField(
        label="Бренд",
        required=False,
        widget=forms.Select(
            attrs={"class": "form-select"}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        brands = (
            Car.objects
            .order_by("brand")
            .values_list("brand", flat=True)
            .distinct()
        )
        self.fields["brand"].choices = [
            ("", "Любой бренд"),
            *((brand, brand) for brand in brands),
        ]

    def clean(self):
        data = super().clean()

        if self.errors:
            return data

        start = data.get("start")
        end = data.get("end")

        if bool(start) != bool(end):
            raise forms.ValidationError(
                "Укажите и начало, и окончание аренды."
            )

        if start and end:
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