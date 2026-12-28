"""CSV export and import, shared by every module.

Export:   return csv_tools.export("employees", COLUMNS, queryset)
          COLUMNS is a list of (header, function that turns one record into a value).
Import:   write an Importer (see apps/hrd/imports.py) and register it in apps.py:
          csv_tools.register_import(EmployeeImport())
"""
import csv
import io
from datetime import date
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone

MAX_BYTES = 1024 * 1024
MAX_ROWS = 1000
# A cell starting with one of these is run as a formula by Excel. Exported text must never do that.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    if isinstance(value, (int, Decimal)):
        return str(value)  # a real number, like -5.00, can't be a formula
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def export(name, columns, records):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}-{timezone.localdate():%Y-%m-%d}.csv"'
    response.write("\ufeff")  # tells Excel the file is UTF-8, so names like "Wulandari" or "Muller" stay readable
    writer = csv.writer(response)
    writer.writerow([header for header, _value in columns])
    for record in records:
        writer.writerow([safe_cell(value(record)) for _header, value in columns])
    return response


def template(importer):
    """An empty file with just the column names, to fill in."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{importer.key}-template.csv"'
    response.write("\ufeff")
    csv.writer(response).writerow(importer.required + importer.optional)
    return response


class CsvRefused(Exception):
    pass


def read(upload_or_text, importer):
    """Turn a CSV file into a list of rows (dicts by column name). Refuses whole files that can't work."""
    if isinstance(upload_or_text, str):
        text = upload_or_text
    else:
        if upload_or_text.size > MAX_BYTES:
            raise CsvRefused("That file is too big. The limit is 1 MB; split it into smaller files.")
        try:
            text = upload_or_text.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise CsvRefused('Save the file as "CSV UTF-8" (in Excel: File, Save As, CSV UTF-8) and try again.')
    if not text.strip():
        raise CsvRefused("That file is empty.")
    # Comma or semicolon: Excel uses a semicolon in countries where the comma is the decimal mark.
    first_line = text.splitlines()[0]
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header = [h.strip().lower().replace(" ", "_") for h in next(reader)]
    missing = [c for c in importer.required if c not in header]
    if missing:
        raise CsvRefused("These columns are missing: " + ", ".join(missing) + ". Download the template to see them all.")
    unknown = [h for h in header if h and h not in importer.required + importer.optional + importer.ignored]
    if unknown:
        raise CsvRefused("These columns are not known: " + ", ".join(unknown) + ". Check the spelling against the template.")
    rows = []
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue  # blank lines at the end are common
        rows.append({h: (cells[i].strip() if i < len(cells) else "") for i, h in enumerate(header) if h})
        if len(rows) > MAX_ROWS:
            raise CsvRefused(f"That file has more than {MAX_ROWS} rows. Split it into smaller files.")
    if not rows:
        raise CsvRefused("That file has column names but no rows.")
    return text, rows


def iso_date(text):
    """Only 2026-12-31: 03/04/2026 means March in some countries and April in others."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def choice(text, choices, default):
    """Accept the stored value or the label people see ("on_leave" or "On leave")."""
    if not text:
        return default
    for value, label in choices:
        if text.lower() in (value.lower(), str(label).lower()):
            return value
    return text  # the form will say it is not a valid choice


class Importer:
    """One kind of record that can be imported. Subclasses fill in the blanks."""

    key = ""            # in the address: /import/<key>/
    title = ""          # "Import employees"
    permission = ""     # needed to import
    required = []       # columns that must be there
    optional = []       # columns that may be there
    ignored = []        # columns from our own export that import does not use
    unique = []         # columns that must not repeat inside one file
    back_url_name = ""  # the list to return to

    def form(self, row, user):
        """A bound form for one row. Its errors are what the preview shows."""
        raise NotImplementedError

    def save(self, form, user):
        return form.save()

    def preview_columns(self):
        return self.required[:3]


_importers = {}


def register_import(importer):
    _importers[importer.key] = importer


def importer_for(key):
    return _importers.get(key)


def check(rows, importer, user):
    """Validate every row. Returns [(line number, row, form, errors)]; line 2 is the first data row."""
    seen = {column: {} for column in importer.unique}
    checked = []
    for number, row in enumerate(rows, start=2):
        form = importer.form(row, user)
        errors = []
        if not form.is_valid():
            for field, messages in form.errors.items():
                label = "" if field == "__all__" else f"{field}: "
                errors += [label + m for m in messages]
        for column in importer.unique:
            value = row.get(column, "").lower()
            if value and value in seen[column]:
                errors.append(f"{column}: same as line {seen[column][value]}")
            elif value:
                seen[column][value] = number
        checked.append((number, row, form, errors))
    return checked
