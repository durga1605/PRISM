"""PLC snapshot dashboard package.

The Redis cache/lock implementation lives in
``Linemonitoring.views.plc_montorning._plc_get_plc_payload`` so the heavy
compute callable stays in one place.  This module is retained as the package
marker for the cache-related helpers; runtime logic is in ``sections.py``.
"""

from Linemonitoring.plc_dashboard import sections

__all__ = ["sections"]
