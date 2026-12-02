from pathlib import Path
from uuid import uuid4
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateDocumentStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=Path(settings.BASE_DIR) / "private_documents")

    def url(self, name):
        raise ValueError("Документ доступен только через защищённый обработчик.")


def document_path(instance, filename):
    return "clients/" + uuid4().hex + Path(filename).suffix.lower()
