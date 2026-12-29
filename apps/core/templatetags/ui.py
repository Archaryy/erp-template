"""Small helpers for every template (loaded automatically, see TEMPLATES in settings)."""
from django import template
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

# Only what is finished, waiting or wrong gets a colour. Everything else is grey: colour must mean something.
TONES = {
    "green": {"paid", "approved", "accepted", "won", "hired", "published", "received", "delivered", "converted", "completed"},
    "amber": {"pending", "partly_paid", "partly_received", "partly_delivered", "on_hold", "paused", "probation", "on_leave"},
    "red": {"rejected", "terminated"},
}


@register.simple_tag
def status(record):
    """The status of a record as a label: {% status invoice %}."""
    tone = next((colour for colour, values in TONES.items() if record.status in values), "grey")
    return format_html('<span class="badge badge-{}">{}</span>', tone, record.get_status_display())


@register.simple_tag(takes_context=True)
def navlink(context, page, label, *also, query=""):
    """A link in a module's menu, marked when it is the open page.

    `also` lists beginnings of other page names that belong to it: {% navlink "sales:quote_list" "Quotes" "quote_" %}"""
    match = context["request"].resolver_match
    here = match is not None and match.view_name == page
    if match is not None and not here and also:
        here = page.startswith(match.namespace + ":") and match.url_name.startswith(also)
    return format_html('<a href="{}{}"{}>{}</a>', reverse(page), query, mark_safe(' aria-current="page"') if here else "", label)
