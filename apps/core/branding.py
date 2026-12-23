"""Company branding: a logo and a colour for the top bar. Rules for both live here."""
import os
import re
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction

LOGO_MAX_BYTES = 1024 * 1024  # 1 MB is plenty for a logo
# Only PNG and JPEG. SVG is refused on purpose: an SVG file can carry scripts.
LOGO_SIGNATURES = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

# The top bar text is white, so the colour must be dark enough to read it on.
# 4.5 is the contrast the WCAG accessibility guideline asks for normal text.
MIN_CONTRAST_WITH_WHITE = 4.5
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def logo_path(instance, filename):
    """A new random name each time, so a browser never shows an old cached logo."""
    return f"branding/logo-{uuid.uuid4().hex[:12]}{os.path.splitext(filename)[1].lower()}"


def check_logo(upload):
    extension = os.path.splitext(upload.name or "")[1].lower()
    if extension not in LOGO_SIGNATURES:
        raise ValidationError("The logo must be a PNG or JPEG image.")
    if upload.size > LOGO_MAX_BYTES:
        raise ValidationError("The logo is too big. The limit is 1 MB.")
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    if not head.startswith(LOGO_SIGNATURES[extension]):
        raise ValidationError(f"That file is not really a {extension.lstrip('.')} image.")


def _channel(value):
    """One colour channel (0-255) as the eye sees its brightness (sRGB to linear light)."""
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def contrast_with_white(hex_colour):
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)
    return 1.05 / (luminance + 0.05)  # white has luminance 1


def validate_brand_colour(value):
    if not HEX_COLOUR.match(value):
        raise ValidationError("Use the form #1e3a8a: a # and six digits or letters a-f.")
    if contrast_with_white(value) < MIN_CONTRAST_WITH_WHITE:
        raise ValidationError("That colour is too light: the white text on the top bar would be hard to read. Pick a darker one.")


def save_settings(form):
    """Save the settings form. A replaced or removed logo is deleted from disk,
    but only once the database change is final."""
    company = form.instance
    old = type(company).objects.filter(pk=company.pk).values_list("logo", flat=True).first() or ""
    with transaction.atomic():
        company = form.save()
        if old and old != company.logo.name:
            storage = company.logo.storage
            transaction.on_commit(lambda: storage.delete(old))
    return company
