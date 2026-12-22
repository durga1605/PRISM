"""Package/module `core.templatetags.nav_tags`."""

import json

from django import template
from django.utils.safestring import mark_safe

from core.nav_module_settings import _normalize_module_key
from core.views.settings.nav_page_settings import (
    build_hidden_sidebar_css,
    get_sidebar_page_catalog,
)

register = template.Library()


@register.simple_tag(takes_context=True)
def nav_page_show(context, page_key):
    """Return page visibility for current role and cell."""
    enabled_map = context.get("nav_pages_enabled") or {}
    return enabled_map.get(page_key, True)


@register.simple_tag(takes_context=True)
def nav_page_visibility_css(context):
    """Debug page visibility CSS."""

    enabled_map = context.get("nav_pages_enabled") or {}
    css = build_hidden_sidebar_css(enabled_map)
    return mark_safe(css)


@register.simple_tag(takes_context=True)
def nav_page_visibility_script(context):
    """Hide disabled links in the rendered DOM as a robust fallback."""
    enabled_map = context.get("nav_pages_enabled") or {}
    hidden_paths = []
    for pages in get_sidebar_page_catalog().values():
        for page in pages:
            if not enabled_map.get(page["key"], True):
                hidden_paths.append(page["path"])

    payload = json.dumps(list(dict.fromkeys(hidden_paths))).replace("</", "<\\/")
    script = (
        "<script>"
        "document.addEventListener('DOMContentLoaded',function(){"
        "var paths=" + payload + ";"
        "paths.forEach(function(path){"
        "document.querySelectorAll('#sidebar-menu a[href]').forEach(function(link){"
        "if(link.getAttribute('href')===path){"
        "var item=link.closest('li');"
        "if(item){item.style.setProperty('display','none','important');}"
        "}"
        "});"
        "});"
        "var menu=document.getElementById('sidebar-menu');"
        "if(menu){"
        "Array.prototype.slice.call(menu.querySelectorAll('ul.sub-nav')).reverse().forEach(function(list){"
        "var parent=list.closest('li');"
        "if(!parent){return;}"
        "var children=Array.prototype.slice.call(list.children).filter(function(child){"
        "return child.tagName==='LI';"
        "});"
        "if(children.length&&children.every(function(child){"
        "return window.getComputedStyle(child).display==='none'||child.style.display==='none';"
        "})){parent.style.setProperty('display','none','important');}"
        "});"
        "}"
        "});"
        "</script>"
    )
    return mark_safe(script)
