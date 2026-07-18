"""Load and update navbar module enable flags in MongoDB."""

from django.core.cache import cache

from core.mongo_connection import get_db_connection_machine
from core.nav_modules import NAV_MODULES, NAV_MODULE_KEYS

COLLECTION = "PMS_nav_module_settings"
CACHE_KEY_PREFIX = "nav_modules_enabled:"
CACHE_SECONDS = 60
ADMIN_ROLE_ID = "2"


def _cache_key(plant_code):
    return f"{CACHE_KEY_PREFIX}{plant_code}"


def ensure_nav_modules_seeded(db):
    """Insert default nav module settings rows if missing."""
    col = db[COLLECTION]
    for mod in NAV_MODULES:
        if mod.get("admin_only"):
            continue
        col.update_one(
            {"module_key": mod["key"]},
            {
                "$setOnInsert": {
                    "module_key": mod["key"],
                    "label": mod["label"],
                    "code": mod["code"],
                    "sort_order": mod["order"],
                    "enabled": True,
                }
            },
            upsert=True,
        )


def get_enabled_map(plant_code):
    """Return {module_key: bool} for all registered modules."""
    if not plant_code:
        return {m["key"]: True for m in NAV_MODULES if not m.get("admin_only")}

    cache_key = _cache_key(plant_code)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    db = get_db_connection_machine(plant_code)
    ensure_nav_modules_seeded(db)
    col = db[COLLECTION]
    rows = list(col.find({}, {"_id": 0, "module_key": 1, "enabled": 1}))
    enabled = {m["key"]: True for m in NAV_MODULES if not m.get("admin_only")}
    for row in rows:
        key = row.get("module_key")
        if key in enabled:
            enabled[key] = bool(row.get("enabled", True))

    cache.set(cache_key, enabled, CACHE_SECONDS)
    return enabled


def list_modules_for_admin(plant_code):
    """Full module list for settings page cards."""
    db = get_db_connection_machine(plant_code)
    ensure_nav_modules_seeded(db)
    col = db[COLLECTION]
    rows = {r["module_key"]: r for r in col.find({}, {"_id": 0})}
    out = []
    for mod in NAV_MODULES:
        if mod.get("admin_only"):
            continue
        row = rows.get(mod["key"], {})
        out.append(
            {
                "key": mod["key"],
                "label": mod.get("label") or row.get("label") or mod["label"],
                "code": mod.get("code") or row.get("code") or "",
                "enabled": bool(row.get("enabled", True)),
                "sort_order": mod["order"],
            }
        )
    out.sort(key=lambda x: x["sort_order"])
    return out


def set_module_enabled(plant_code, module_key, enabled, employee_code=""):
    """Enable or disable a navbar module for a plant."""
    if module_key not in NAV_MODULE_KEYS or module_key == "settings":
        return False
    db = get_db_connection_machine(plant_code)
    ensure_nav_modules_seeded(db)
    col = db[COLLECTION]
    mod = next((m for m in NAV_MODULES if m["key"] == module_key), None)
    if not mod:
        return False
    col.update_one(
        {"module_key": module_key},
        {
            "$set": {
                "enabled": bool(enabled),
                "updated_by": employee_code or "",
            },
            "$setOnInsert": {
                "label": mod["label"],
                "code": mod["code"],
                "sort_order": mod["order"],
            },
        },
        upsert=True,
    )
    cache.delete(_cache_key(plant_code))
    return True


def is_nav_admin(role_id):
    """Return True if role_id is the nav admin role."""
    return str(role_id or "") == ADMIN_ROLE_ID


def module_visible(enabled_map, role_id, module_key):
    """Return whether a module should show for this role."""
    if module_key == "settings":
        return is_nav_admin(role_id)
    if is_nav_admin(role_id):
        return True
    return enabled_map.get(module_key, True)
