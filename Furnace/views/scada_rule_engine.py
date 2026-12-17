"""
Generic SCADA parameter rule engine.

Supports structured spec + alert rules without free-text parsing.
New rule types: register evaluator in SPEC_EVALUATORS / ALERT_HOOKS.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))

# ---------------------------------------------------------------------------
# Spec rule types (is actual value within specification?)
# ---------------------------------------------------------------------------
SPEC_RULE_TYPES = (
    "range",  # min_value .. max_value
    "tolerance",  # center_value ± tolerance
    "setpoint_tolerance",  # set_point ± tolerance
    "max",  # actual < max_value (or <=)
    "min",  # actual > min_value
    "exact",  # actual == expected_value
    "categorical",  # actual in allowed_values
    "zero",  # actual == 0 (or != 0 if operator ne)
    "ht_sheet",  # compare vs HT process sheet value map
    "none",  # no numeric/categorical check
)

# ---------------------------------------------------------------------------
# Alert rule types (when to raise alert after violation)
# ---------------------------------------------------------------------------
ALERT_RULE_TYPES = (
    "immediate",  # alert on first out-of-spec sample
    "duration_out_of_spec",  # continuous out-of-spec for duration_minutes
    "process_stage",  # only while process_stage matches
    "multi_param",  # out-of-spec AND dependency conditions true
    "time_relative",  # tighter/looser limits near an event (e.g. quench)
)


def _to_float(value: Any) -> Optional[float]:
    """Convert value to float."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_text(value: Any) -> str:
    """Normalize text."""
    return str(value).strip() if value is not None else ""


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    """Compare actual and expected values."""
    op = (operator or "eq").lower()
    a_num = _to_float(actual)
    e_num = _to_float(expected)

    if a_num is not None and e_num is not None:
        left, right = a_num, e_num
    else:
        left, right = _normalize_text(actual).lower(), _normalize_text(expected).lower()

    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "lt":
        return a_num is not None and e_num is not None and a_num < e_num
    if op == "lte":
        return a_num is not None and e_num is not None and a_num <= e_num
    if op == "gt":
        return a_num is not None and e_num is not None and a_num > e_num
    if op == "gte":
        return a_num is not None and e_num is not None and a_num >= e_num
    if op == "in":
        allowed = expected if isinstance(expected, (list, tuple, set)) else [expected]
        return _normalize_text(actual).lower() in {
            _normalize_text(x).lower() for x in allowed
        }
    return False


def eval_range(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate range."""
    num = _to_float(actual)
    if num is None:
        return False, "non-numeric actual"
    lo = _to_float(rule.get("min_value"))
    hi = _to_float(rule.get("max_value"))
    if lo is None or hi is None:
        return True, "range incomplete — skipped"
    if lo <= num <= hi:
        return True, "in range"
    return False, f"{num} outside [{lo}, {hi}]"


def eval_tolerance(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate tolerance."""
    num = _to_float(actual)
    center = _to_float(rule.get("center_value"))
    tol = _to_float(rule.get("tolerance"))
    if num is None or center is None or tol is None:
        return True, "tolerance incomplete — skipped"
    if abs(num - center) <= tol:
        return True, "within tolerance"
    return False, f"{num} outside {center}±{tol}"


def eval_setpoint_tolerance(actual: Any, rule: Dict, ctx: Dict) -> Tuple[bool, str]:
    """Evaluate setpoint tolerance."""
    num = _to_float(actual)
    tol = _to_float(rule.get("tolerance"))
    sp = _to_float(rule.get("center_value"))
    if sp is None:
        sp = _to_float(ctx.get("set_point"))
    if num is None or sp is None or tol is None:
        return True, "setpoint tolerance incomplete — skipped"
    if abs(num - sp) <= tol:
        return True, "within set-point tolerance"
    return False, f"{num} outside set-point {sp}±{tol}"


def eval_max(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate max."""
    num = _to_float(actual)
    hi = _to_float(rule.get("max_value"))
    if num is None or hi is None:
        return True, "max incomplete — skipped"
    op = (rule.get("operator") or "lt").lower()
    ok = num < hi if op == "lt" else num <= hi
    return (True, "ok") if ok else (False, f"{num} exceeds max {hi}")


def eval_min(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate min."""
    num = _to_float(actual)
    lo = _to_float(rule.get("min_value"))
    if num is None or lo is None:
        return True, "min incomplete — skipped"
    op = (rule.get("operator") or "gt").lower()
    ok = num > lo if op == "gt" else num >= lo
    return (True, "ok") if ok else (False, f"{num} below min {lo}")


def eval_exact(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate exact."""
    expected = rule.get("expected_value")
    op = rule.get("operator") or "eq"
    ok = _compare(actual, op, expected)
    return (True, "match") if ok else (False, f"{actual} != {expected}")


def eval_categorical(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate categorical."""
    allowed = rule.get("allowed_values") or []
    if not allowed:
        expected = rule.get("expected_value")
        allowed = [expected] if expected is not None else []
    if not allowed:
        return True, "no categories — skipped"
    ok = _normalize_text(actual).lower() in {
        _normalize_text(x).lower() for x in allowed
    }
    return (True, "ok") if ok else (False, f"{actual} not in {allowed}")


def eval_zero(actual: Any, rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate zero."""
    num = _to_float(actual)
    if num is None:
        return False, "non-numeric actual"
    op = (rule.get("operator") or "eq").lower()
    if op == "ne":
        ok = num != 0
        return (True, "non-zero") if ok else (False, "actual is zero")
    ok = num == 0
    return (True, "zero") if ok else (False, f"actual {num} is not zero")


def eval_ht_sheet(actual: Any, rule: Dict, ctx: Dict) -> Tuple[bool, str]:
    """Compare against HT process sheet value provided in context."""
    sheet = ctx.get("ht_sheet_values") or {}
    param_key = ctx.get("param_key") or ""
    sheet_key = rule.get("ht_sheet_key") or param_key
    expected = sheet.get(sheet_key)
    if expected is None:
        return True, "HT sheet value missing — skipped"
    tol = _to_float(rule.get("tolerance"))
    a_num = _to_float(actual)
    e_num = _to_float(expected)
    if a_num is not None and e_num is not None and tol is not None:
        if abs(a_num - e_num) <= tol:
            return True, "matches HT sheet"
        return False, f"{a_num} outside HT sheet {e_num}±{tol}"
    if _normalize_text(actual).lower() == _normalize_text(expected).lower():
        return True, "matches HT sheet"
    return False, f"{actual} != HT sheet {expected}"


def eval_none(_actual: Any, _rule: Dict, _ctx: Dict) -> Tuple[bool, str]:
    """Evaluate none."""
    return True, "no spec rule"


SPEC_EVALUATORS: Dict[str, Callable[..., Tuple[bool, str]]] = {
    "range": eval_range,
    "tolerance": eval_tolerance,
    "setpoint_tolerance": eval_setpoint_tolerance,
    "max": eval_max,
    "min": eval_min,
    "exact": eval_exact,
    "categorical": eval_categorical,
    "zero": eval_zero,
    "ht_sheet": eval_ht_sheet,
    "none": eval_none,
}


def evaluate_spec(
    actual: Any,
    spec_rule: Optional[Dict],
    set_point: Any = None,
    ctx: Optional[Dict] = None,
) -> Tuple[bool, str]:
    """Evaluate spec."""
    rule = spec_rule or {"rule_type": "none"}
    rule_type = (rule.get("rule_type") or "none").lower()
    evaluator = SPEC_EVALUATORS.get(rule_type, eval_none)
    context = dict(ctx or {})
    context["set_point"] = set_point
    return evaluator(actual, rule, context)


def dependencies_met(dependencies: List[Dict], actuals: Dict[str, Any]) -> bool:
    """Evaluate dependencies."""
    if not dependencies:
        return True
    for dep in dependencies:
        key = (dep.get("param_key") or "").strip()
        if not key:
            continue
        if key not in actuals:
            return False
        if not _compare(
            actuals.get(key), dep.get("operator") or "eq", dep.get("value")
        ):
            return False
    return True


def should_evaluate_alert(
    alert_rule: Optional[Dict],
    process_stage: Optional[str],
    actuals: Dict[str, Any],
    event_context: Optional[Dict] = None,
) -> Tuple[bool, str]:
    """
    Gate whether out-of-spec should count toward alerting right now.
    Returns (active, reason).
    """
    rule = alert_rule or {}
    if rule.get("enabled") is False:
        return False, "alert disabled"

    rule_type = (rule.get("rule_type") or "duration_out_of_spec").lower()

    if rule_type == "process_stage":
        expected = _normalize_text(rule.get("process_stage")).lower()
        current = _normalize_text(process_stage).lower()
        if expected and current != expected:
            return False, f"stage {current or '-'} != {expected}"
        if not dependencies_met(rule.get("dependencies") or [], actuals):
            return False, "dependency not met"
        return True, "process stage active"

    if rule_type == "multi_param":
        if not dependencies_met(rule.get("dependencies") or [], actuals):
            return False, "dependency not met"
        return True, "multi-param active"

    if rule_type == "time_relative":
        # event_context: {event_name, minutes_to_event}
        rel = rule.get("time_relative") or {}
        event_name = _normalize_text(rel.get("event")).lower()
        window = _to_float(rel.get("window_minutes"))
        ctx = event_context or {}
        if event_name and _normalize_text(ctx.get("event")).lower() != event_name:
            return False, "event not active"
        minutes = _to_float(ctx.get("minutes_to_event"))
        if window is not None and minutes is not None and minutes > window:
            return False, "outside time window"
        if not dependencies_met(rule.get("dependencies") or [], actuals):
            return False, "dependency not met"
        return True, "time-relative active"

    # immediate / duration_out_of_spec
    if not dependencies_met(rule.get("dependencies") or [], actuals):
        return False, "dependency not met"
    return True, "alert gate open"


def effective_spec_for_time_relative(
    spec_rule: Optional[Dict], alert_rule: Optional[Dict], event_context: Optional[Dict]
) -> Optional[Dict]:
    """
    Optionally override tolerance when near an event.
    Example: ±5 just before quench, ±15 within 30 min before quench.
    """
    alert = alert_rule or {}
    if (alert.get("rule_type") or "").lower() != "time_relative":
        return spec_rule
    rel = alert.get("time_relative") or {}
    overrides = rel.get("spec_overrides") or []
    if not overrides:
        # single override fields on time_relative
        if rel.get("tolerance") is not None and spec_rule:
            merged = dict(spec_rule)
            merged["tolerance"] = rel.get("tolerance")
            return merged
        return spec_rule

    minutes = _to_float((event_context or {}).get("minutes_to_event"))
    if minutes is None:
        return spec_rule

    # Pick first matching window: {max_minutes_before, tolerance, ...}
    for item in sorted(
        overrides, key=lambda x: _to_float(x.get("max_minutes_before")) or 0
    ):
        max_before = _to_float(item.get("max_minutes_before"))
        if max_before is not None and minutes <= max_before:
            merged = dict(spec_rule or {})
            for field in (
                "tolerance",
                "min_value",
                "max_value",
                "center_value",
                "rule_type",
                "operator",
            ):
                if field in item and item[field] is not None:
                    merged[field] = item[field]
            return merged
    return spec_rule


def duration_threshold_seconds(alert_rule: Optional[Dict]) -> float:
    """Evaluate duration threshold in seconds."""
    rule = alert_rule or {}
    rule_type = (rule.get("rule_type") or "duration_out_of_spec").lower()
    if rule_type == "immediate":
        return 0.0
    minutes = _to_float(rule.get("duration_minutes"))
    if minutes is None:
        minutes = 0.0
    return max(0.0, minutes * 60.0)


def summarize_spec(spec_rule: Optional[Dict], set_point: Any = None) -> str:
    """Summarize spec."""
    rule = spec_rule or {}
    t = (rule.get("rule_type") or "none").lower()
    if t == "range":
        return f"{rule.get('min_value')} to {rule.get('max_value')}"
    if t == "tolerance":
        return f"{rule.get('center_value')} ± {rule.get('tolerance')}"
    if t == "setpoint_tolerance":
        sp = rule.get("center_value")
        if sp is None:
            sp = set_point
        return f"Set point {sp} ± {rule.get('tolerance')}"
    if t == "max":
        return f"{'<' if (rule.get('operator') or 'lt') == 'lt' else '≤'} {rule.get('max_value')}"
    if t == "min":
        return f"{'>' if (rule.get('operator') or 'gt') == 'gt' else '≥'} {rule.get('min_value')}"
    if t == "exact":
        return f"= {rule.get('expected_value')}"
    if t == "categorical":
        vals = rule.get("allowed_values") or [rule.get("expected_value")]
        return ", ".join(str(v) for v in vals if v is not None)
    if t == "zero":
        return (
            "must be 0"
            if (rule.get("operator") or "eq") == "eq"
            else "must be non-zero"
        )
    if t == "ht_sheet":
        return "As per HT Process Sheet"
    return ""


def summarize_alert(alert_rule: Optional[Dict]) -> str:
    """Summarize alert."""
    rule = alert_rule or {}
    t = (rule.get("rule_type") or "").lower()
    if t == "immediate":
        return "Alert immediately when out of spec"
    if t == "duration_out_of_spec":
        return f"Out of spec for more than {rule.get('duration_minutes')} minutes"
    if t == "process_stage":
        return f"During {rule.get('process_stage') or 'stage'}: out of spec"
    if t == "multi_param":
        return "Out of spec when dependency conditions true"
    if t == "time_relative":
        rel = rule.get("time_relative") or {}
        return f"Near {rel.get('event') or 'event'} (window {rel.get('window_minutes')} min)"
    return ""


def now_ist() -> datetime:
    """Return current time in IST."""
    return datetime.now(IST)
