"""Files on records. Any module can switch it on for a model, in its apps.py:

    from apps.core import attachments
    attachments.allow(
        self.get_model("Employee"),
        view="hrd.change_employee",          # a permission key, or a function (user, record) -> bool
        change="hrd.change_employee",        # who may upload and delete
        url=lambda e: reverse("hrd:employee_detail", args=[e.pk]),   # where to go back to
    )

and show the box on the record's page with  {% load attachment_tags %}{% attachments record %}
"""
import os
from dataclasses import dataclass
from typing import Callable

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from .models import Attachment

# Extension -> how the file must start. Checking the content stops a renamed .exe or .html.
SIGNATURES = {
    ".pdf": [b"%PDF-"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".docx": [b"PK\x03\x04"],  # Word and Excel files are zip files inside
    ".xlsx": [b"PK\x03\x04"],
    ".txt": None,  # plain text: checked separately
    ".csv": None,
}


def max_bytes():
    return getattr(settings, "ATTACHMENT_MAX_MB", 5) * 1024 * 1024


class AttachmentRefused(Exception):
    pass


@dataclass
class Rule:
    view: object
    change: object
    url: Callable


_rules = {}


def allow(model, *, view, change, url):
    _rules[model] = Rule(view, change, url)


def rule_for(model):
    return _rules.get(model)


def _passes(check, user, record):
    return user.has_perm(check) if isinstance(check, str) else bool(check(user, record))


def can_view(user, record):
    rule = rule_for(type(record))
    return rule is not None and _passes(rule.view, user, record)


def can_change(user, record):
    rule = rule_for(type(record))
    return can_view(user, record) and _passes(rule.change, user, record)


def back_url(record):
    return rule_for(type(record)).url(record)


def attachments_of(record):
    return Attachment.objects.filter(
        content_type=ContentType.objects.get_for_model(record), object_id=record.pk,
    ).select_related("uploaded_by")


def check_file(upload):
    """Refuse anything too big, of the wrong type, or whose content does not match its name."""
    name = os.path.basename(upload.name or "")
    extension = os.path.splitext(name)[1].lower()
    if extension not in SIGNATURES:
        raise AttachmentRefused(
            f"{extension or 'Files without an extension'} can't be attached. Allowed: "
            + ", ".join(sorted(e.lstrip(".") for e in SIGNATURES)) + "."
        )
    if upload.size > max_bytes():
        raise AttachmentRefused(f"That file is too big. The limit is {max_bytes() // (1024 * 1024)} MB.")
    if upload.size == 0:
        raise AttachmentRefused("That file is empty.")
    upload.seek(0)
    head = upload.read(2048)
    upload.seek(0)
    starts = SIGNATURES[extension]
    if starts is None:
        if b"\x00" in head:
            raise AttachmentRefused("That file is not plain text.")
    elif not any(head.startswith(s) for s in starts):
        raise AttachmentRefused(f"That file is not really a {extension.lstrip('.')} file.")
    return name


def add_attachment(record, upload, user):
    name = check_file(upload)
    return Attachment.objects.create(
        record=record, file=upload, original_name=name[:255], size=upload.size, uploaded_by=user,
    )


def delete_attachment(attachment):
    """Remove the row, and the file on disk once the database change is final."""
    storage, name = attachment.file.storage, attachment.file.name
    with transaction.atomic():
        attachment.delete()
        transaction.on_commit(lambda: storage.delete(name))
