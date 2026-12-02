import re
from django import forms
from django.core.exceptions import ValidationError
from .models import ClientProfile

MAX_DOCUMENT_SIZE = 5 * 1024 * 1024


def validate_document(file):
    if not file or not 0 < file.size <= MAX_DOCUMENT_SIZE:
        raise ValidationError("Выберите непустой файл размером до 5 МБ.")
    name = file.name.lower()
    file.seek(0)
    header = file.read(16)
    file.seek(max(0, file.size - 1024))
    tail = file.read()
    file.seek(0)
    valid = (
        name.endswith(".pdf") and header.startswith(b"%PDF-") and tail.rstrip().endswith(b"%%EOF")
        or name.endswith((".jpg", ".jpeg")) and header.startswith(b"\xff\xd8\xff") and tail.endswith(b"\xff\xd9")
        or name.endswith(".png") and header.startswith(b"\x89PNG\r\n\x1a\n") and tail.endswith(b"IEND\xaeB`\x82")
    )
    if not valid:
        raise ValidationError("Допустимы PDF, JPG и PNG с соответствующим содержимым.")
    return file


class ClientProfileForm(forms.ModelForm):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    class Meta:
        model = ClientProfile
        fields = ("full_name", "phone", "email", "document_front", "passport_image")
        widgets = {
            "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone": forms.TextInput(attrs={"autocomplete": "tel", "type": "tel"}),
            "passport_image": forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
            "document_front": forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["revision"].initial = self.instance.revision
        self.fields["email"].required = True
        if not self.instance.email and self.instance.user_id:
            self.initial["email"] = self.instance.user.email
        for name in ("document_front", "passport_image"):
            self.fields[name].required = not bool(getattr(self.instance, name))
            self.fields[name].help_text = "PDF, JPG или PNG, до 5 МБ. Документы проверяет сотрудник."

    def clean_full_name(self):
        value = " ".join(self.cleaned_data["full_name"].split())
        if len(value.split()) < 2:
            raise ValidationError("Укажите фамилию и имя, отчество — при наличии.")
        return value

    def clean_phone(self):
        raw = self.cleaned_data["phone"].strip()
        if not re.fullmatch(r"\+?[0-9() -]+", raw):
            raise ValidationError("Проверьте номер телефона.")
        digits = re.sub(r"\D", "", raw)
        if not 10 <= len(digits) <= 15:
            raise ValidationError("Нужно от 10 до 15 цифр.")
        return ("+" if raw.startswith("+") else "") + digits

    def clean_email(self):
        return self.cleaned_data["email"].strip()

    def clean(self):
        data = super().clean()
        for name, label in (("document_front", "лицевую сторону удостоверения"),
                            ("passport_image", "страницу паспорта с фотографией")):
            if not data.get(name):
                self.add_error(name, "Прикрепите " + label + ".")
            elif name in self.files:
                try:
                    validate_document(data[name])
                except ValidationError as error:
                    self.add_error(name, error)
        return data


class ClientDecisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    decision = forms.ChoiceField(
        label="Решение",
        choices=(("approved", "Подтвердить"), ("rejected", "Отклонить")),
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "При подтверждении необязательно. При отклонении укажите причину."}),
    )

    def clean(self):
        data = super().clean()
        data["comment"] = data.get("comment", "").strip()
        if data.get("decision") == "rejected" and not data["comment"]:
            self.add_error("comment", "Укажите причину отклонения.")
        return data
