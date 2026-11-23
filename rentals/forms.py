from django import forms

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
        if data.get("start_time") and data.get("end_time"):
            check_booking(self.user, self.car, data["start_time"], data["end_time"])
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
