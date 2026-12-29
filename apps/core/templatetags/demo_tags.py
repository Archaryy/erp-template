from django import template

from apps.core import demo

register = template.Library()


@register.simple_tag
def demo_visitors():
    """The people a visitor of the public demo can look around as."""
    return demo.visitors()
