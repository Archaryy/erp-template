from django import template

from apps.core import attachments as rules
from apps.core import demo

register = template.Library()


@register.inclusion_tag("components/_attachments.html", takes_context=True)
def attachments(context, record):
    """The attachments box for one record. Shows nothing to people who may not see the files."""
    user = context["request"].user
    visible = rules.can_view(user, record)
    return {
        "visible": visible,
        "demo": demo.is_on(),  # no uploads there
        "items": list(rules.attachments_of(record)) if visible else [],
        "can_change": visible and rules.can_change(user, record),
        "record": record,
        "content_type_id": rules.ContentType.objects.get_for_model(record).pk,
        "csrf_token": context.get("csrf_token"),
        "max_mb": rules.max_bytes() // (1024 * 1024),
        "allowed": ", ".join(sorted(e.lstrip(".") for e in rules.SIGNATURES)),
    }
