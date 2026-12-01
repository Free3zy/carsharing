from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from .pricing import check_duration

from .models import Maintenance
from .rules import check_booking, check_maintenance


class BookingForm(forms.Form):
    start_time = forms.DateTimeField(label="Начало аренды", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "form-control"}))
    end_time = forms.DateTimeField(label="Окончание аренды", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "form-control"}))

    def __init__(self, *args, user, car, **kwargs):
        super().__init__(*args, **kwargs)
        self.user, self.car = user, car

    def clean(self):
        data = super().clean()
        start, end = data.get("start_time"), data.get("end_time")
        if start and end:
            if start < timezone.now():
                self.add_error("start_time", "Начало аренды уже прошло.")
            try:
                check_duration(start, end)
            except ValidationError as error:
                self.add_error("end_time", error)
            if not self.errors:
                check_booking(self.user, self.car, start, end)
        return data


class MaintenanceForm(forms.ModelForm):
    class Meta:
        model = Maintenance
        fields = ["car", "start_time", "end_time", "description", "is_cancelled"]

    def clean(self):
        data = super().clean()
        if all(data.get(key) for key in ("car", "start_time", "end_time")):
            # Админка Django оборачивает проверку формы и сохранение POST в atomic().
            check_maintenance(data["car"], data["start_time"], data["end_time"],
                              data.get("is_cancelled", False), self.instance.pk)
        return data
