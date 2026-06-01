"""Package/module `core.templatetags.nav_tags`."""

from django import template

from core.nav_module_settings import module_visible

register = template.Library()


@register.simple_tag(takes_context=True)
def nav_show(context, module_key):
    """True if this navbar module should render for the current user."""
    enabled = context.get("nav_modules_enabled") or {}
    role_id = context.get("role_id", "")
    return module_visible(enabled, role_id, module_key)
