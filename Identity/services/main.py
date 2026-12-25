PLANT_CODE_ALIASES = {
    "002": "002",
    "045": "002",
    "001": "002",
}

COE_ROLE_ID = "11"


def resolve_plant_code(plant_code):
    """Map AMS location codes to the plant code used for DB access."""
    code = str(plant_code or "").strip()
    if not code:
        return code
    normalized = code.zfill(3) if code.isdigit() else code
    return PLANT_CODE_ALIASES.get(normalized, code)


def is_coe_plant(plant_code):
    """True for AMS location codes that map to COE (002 / 045)."""
    code = str(plant_code or "").strip()
    if not code:
        return False
    normalized = code.zfill(3) if code.isdigit() else code
    return normalized in PLANT_CODE_ALIASES


def default_role_for_new_user(ams_plant_code):
    """Default role for first-time login (no employee record yet). COE → 11."""
    return COE_ROLE_ID if is_coe_plant(ams_plant_code) else "1"
