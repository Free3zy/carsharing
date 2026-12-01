from django import forms
from .models import Maintenance
from .rules import check_maintenance


class StaffMaintenanceForm(forms.ModelForm):
    class Meta:
        model = Maintenance
        fields = ("car", "start_time", "end_time", "description")
        labels = {"start_time": "Начало ТО", "end_time": "Окончание ТО"}
        widgets = {
            "start_time": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "end_time": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        data = super().clean()
        if all(data.get(key) for key in ("car", "start_time", "end_time")):
            check_maintenance(data["car"], data["start_time"], data["end_time"])
        return data
