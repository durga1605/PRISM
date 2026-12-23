"""PLC snapshot dashboard package.

Keeps the per-section API endpoints separate from the large legacy view module,
which still owns the MongoDB aggregation/payload build and the Redis cache lock.
"""

from Linemonitoring.plc_dashboard import sections

__all__ = ["sections"]
