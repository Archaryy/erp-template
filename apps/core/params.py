"""Reading values from the page address (?department=3), where anyone can type anything."""


def whole_number(text):
    """The number in the text, or None. isdigit() alone is not enough: it says yes to "\u00b2",
    which int() then refuses. Longer than 18 digits is no id either, and may not fit the database."""
    text = str(text or "")
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 18 else None
