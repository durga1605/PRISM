"""Role-specific visibility settings for links in the sidebar navigation."""

import hashlib
import re
from functools import lru_cache
from html.parser import HTMLParser

from django.core.cache import cache
from django.template.loader import render_to_string
from django.urls import Resolver404, resolve

from core.mongo_connection import get_db_connection_machine
from core.nav_modules import COLLAPSE_ID_TO_KEY, URL_NAME_TO_KEY, get_nav_modules
from core.role_module_settings import list_modules_for_role_admin
from core.utils import normalize_role_id

COLLECTION = "PMS_nav_role_page_settings"
CACHE_KEY_PREFIX = "nav_role_pages_enabled:"

CATEGORY_MODULE_ALIASES = {
    "customer master": "cell_master",
    "final assembly": "final_assembly",
    "downtime": "downtime",
    "machine": "machine",
    "line master": "line_master",
    "costing": "costing",
    "packing": "packing",
    "tool management": "tool_management",
    "tool calibration": "tool_calibration",
}


class _SidebarParser(HTMLParser):
    """Extract nested menu labels and links from the rendered sidebar template."""

    def __init__(self):
        super().__init__()
        self.roots = []
        self.items = []
        self.anchors = []
        self.label_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li":
            item = {"children": [], "anchors": []}
            if self.items:
                self.items[-1]["children"].append(item)
            else:
                self.roots.append(item)
            self.items.append(item)
        elif tag == "a":
            anchor = {"attrs": attrs, "label": ""}
            if self.items:
                self.items[-1]["anchors"].append(anchor)
            self.anchors.append(anchor)
        elif tag == "span" and "item-name" in attrs.get("class", "").split():
            self.label_depth += 1

    def handle_endtag(self, tag):
        if tag == "li" and self.items:
            self.items.pop()
        elif tag == "a" and self.anchors:
            self.anchors.pop()
        elif tag == "span" and self.label_depth:
            self.label_depth -= 1

    def handle_data(self, data):
        if self.label_depth and self.anchors:
            self.anchors[-1]["label"] += data


def _module_key_for_root(root, module_labels):
    if not root["anchors"]:
        return None
    href = root["anchors"][0]["attrs"].get("href", "")
    collapse_id = href[1:] if href.startswith("#") else ""
    module_key = COLLAPSE_ID_TO_KEY.get(collapse_id)
    if module_key:
        return module_key

    label = re.sub(r"[^a-z0-9]", "", root["anchors"][0]["label"].casefold())
    return module_labels.get(label)


def _walk_menu_items(item, categories, parent_ids, module_parent_id):
    for child in item["children"]:
        if not child["anchors"]:
            continue
        anchor = child["anchors"][0]
        href = anchor["attrs"].get("href", "")
        label = anchor["label"].strip()
        if href.startswith("#") and child["children"]:
            collapse_id = href[1:]
            yield from _walk_menu_items(
                child,
                categories + ([label] if label else []),
                parent_ids + [collapse_id],
                module_parent_id,
            )
        elif href.startswith("/"):
            yield {
                "key": href,
                "label": label or href,
                "path": href,
                "category": " / ".join(categories),
                "parent_ids": list(parent_ids) + [module_parent_id],
            }


@lru_cache(maxsize=1)
def get_sidebar_page_catalog():
    """Return page options by module, using the rendered sidebar as the source."""
    module_defs = [mod for mod in get_nav_modules() if not mod.get("no_toggle")]
    module_labels = {
        re.sub(r"[^a-z0-9]", "", str(mod.get("label", "")).casefold()): mod["key"]
        for mod in module_defs
    }
    all_enabled = {mod["key"]: True for mod in get_nav_modules()}
    markup = render_to_string(
        "layouts/navbar_modules.html",
        {"nav_modules_enabled": all_enabled, "is_readonly_view": False},
    )
    markup += render_to_string(
        "layouts/navbar_settings.html",
        {"is_nav_admin": True, "nav_modules_enabled": all_enabled},
    )
    parser = _SidebarParser()
    parser.feed(markup)

    catalog = {mod["key"]: [] for mod in module_defs}
    for root in parser.roots:
        module_key = _module_key_for_root(root, module_labels)
        if not root["anchors"]:
            continue

        root_href = root["anchors"][0]["attrs"].get("href", "")
        module_parent_id = (
            root_href[1:] if root_href.startswith("#") and module_key in catalog else ""
        )
        pages = list(_walk_menu_items(root, [], [], module_parent_id))
        if module_key in catalog:
            catalog[module_key].extend(pages)

        for page in pages:
            category_parts = page["category"].split(" / ") if page["category"] else []
            alias_keys = []
            if category_parts:
                category_alias = CATEGORY_MODULE_ALIASES.get(
                    category_parts[0].casefold()
                )
                if category_alias:
                    alias_keys.append((category_alias, " / ".join(category_parts[1:])))
            try:
                route_name = resolve(page["path"]).url_name
            except Resolver404:
                route_name = None
            route_alias = URL_NAME_TO_KEY.get(route_name)
            if route_alias in catalog and route_alias != module_key:
                alias_keys.append((route_alias, ""))

            for alias_key, category in alias_keys:
                alias_page = dict(page)
                alias_page["category"] = category
                if not any(
                    item["key"] == alias_page["key"] for item in catalog[alias_key]
                ):
                    catalog[alias_key].append(alias_page)

    for pages in catalog.values():
        pages.sort(key=lambda item: (item["category"], item["label"].casefold()))
    return catalog


def _normalize_cell_name(cell_name):
    return (cell_name or "").strip()


def _cache_key(plant_code, role_id, cell_name=""):
    cell_value = _normalize_cell_name(cell_name)

    cell_hash = hashlib.sha256(cell_value.encode("utf-8")).hexdigest()[:16]

    return (
        f"nav_role_pages_enabled_"
        f"{(plant_code or '').strip()}_"
        f"{normalize_role_id(role_id) or '0'}_"
        f"{cell_hash}"
    )


def _page_key_set():
    return {
        page["key"] for pages in get_sidebar_page_catalog().values() for page in pages
    }


def list_page_settings_for_role(plant_code, role_id, module_key, cell_name=""):
    """List page toggles and available categories for one role/module."""
    modules = list_modules_for_role_admin(plant_code, role_id)
    module = next((item for item in modules if item["key"] == module_key), None)
    if not module:
        return None

    pages = get_sidebar_page_catalog().get(module_key, [])
    db = get_db_connection_machine(plant_code)
    normalized_cell = _normalize_cell_name(cell_name)
    rows = {}
    for row in db[COLLECTION].find(
        {"role_id": normalize_role_id(role_id)},
        {"_id": 0, "page_key": 1, "enabled": 1, "cell_name": 1},
    ):
        row_cell = _normalize_cell_name(row.get("cell_name"))
        if row_cell == normalized_cell:
            rows[row["page_key"]] = row
    categories = list(
        dict.fromkeys(page["category"] for page in pages if page["category"])
    )
    return {
        "module": module,
        "categories": categories,
        "pages": [
            {
                "key": page["key"],
                "label": page["label"],
                "category": page["category"],
                "enabled": bool(rows.get(page["key"], {}).get("enabled", True)),
            }
            for page in pages
        ],
    }


def set_role_page_enabled(
    plant_code,
    role_id,
    module_key,
    page_key,
    enabled,
    employee_code="",
    cell_name="",
):
    """Persist a page visibility toggle after validating its module association."""
    modules = list_modules_for_role_admin(plant_code, role_id)
    if module_key not in {module["key"] for module in modules}:
        return False

    pages = get_sidebar_page_catalog().get(module_key, [])
    page = next((item for item in pages if item["key"] == page_key), None)
    if not page:
        return False

    normalized_role = normalize_role_id(role_id)
    if not normalized_role:
        return False
    db = get_db_connection_machine(plant_code)
    normalized_cell = _normalize_cell_name(cell_name)
    db[COLLECTION].update_one(
        {
            "role_id": normalized_role,
            "page_key": page_key,
            "cell_name": normalized_cell,
        },
        {
            "$set": {
                "enabled": bool(enabled),
                "updated_by": employee_code or "",
                "cell_name": normalized_cell,
            },
            "$setOnInsert": {
                "role_id": normalized_role,
                "page_key": page_key,
                "label": page["label"],
            },
        },
        upsert=True,
    )
    cache.delete(_cache_key(plant_code, normalized_role, normalized_cell))
    cache.delete(_cache_key(plant_code, normalized_role))
    return True


def get_nav_page_enabled_map(
    plant_code,
    role_id,
    *,
    is_cross_plant_view=False,
    cell_name="",
):
    """Return per-page visibility for the active plant and role."""
    page_keys = _page_key_set()
    if is_cross_plant_view:
        return {key: True for key in page_keys}

    normalized_role = normalize_role_id(role_id)
    if not plant_code or not normalized_role:
        return {key: True for key in page_keys}

    normalized_cell = _normalize_cell_name(cell_name)
    db = get_db_connection_machine(plant_code)
    enabled = {key: True for key in page_keys}
    legacy = {}
    scoped = {}

    for row in db[COLLECTION].find(
        {"role_id": normalized_role},
        {"_id": 0, "page_key": 1, "enabled": 1, "cell_name": 1},
    ):

        page_key = row.get("page_key")
        if page_key not in enabled:
            continue
        row_cell = _normalize_cell_name(row.get("cell_name"))
        if not row_cell and not normalized_cell:
            legacy[page_key] = bool(row.get("enabled", True))
        elif row_cell == normalized_cell:
            scoped[page_key] = bool(row.get("enabled", True))

    if not normalized_cell:
        for page_key, value in legacy.items():
            enabled[page_key] = value
    for page_key, value in scoped.items():
        enabled[page_key] = value

    return enabled


def build_hidden_sidebar_css(enabled_map):
    """Build CSS that removes disabled links and any now-empty menu groups."""
    catalog = get_sidebar_page_catalog()
    page_parent_ids = {}
    page_paths = {}
    for pages in catalog.values():
        for page in pages:
            page_paths[page["key"]] = page["path"]
            for parent_id in page["parent_ids"]:
                if parent_id:
                    page_parent_ids.setdefault(parent_id, set()).add(page["key"])

    hidden = []
    for page_key, path in page_paths.items():
        if not enabled_map.get(page_key, True):
            escaped = path.replace("\\", "\\\\").replace('"', '\\"')
            hidden.append(f'a[href="{escaped}"]')
            hidden.append(f'li:has(> a[href="{escaped}"])')

    for parent_id, page_keys in page_parent_ids.items():
        if page_keys and all(not enabled_map.get(key, True) for key in page_keys):
            escaped = parent_id.replace("\\", "\\\\").replace('"', '\\"')
            hidden.append(f'li:has(> a[href="#{escaped}"])')

    return ",".join(hidden) + "{display:none!important;}" if hidden else ""
