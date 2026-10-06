"""Formatting utilities for the FANUC monitoring dashboard."""


def format_duration(seconds):
    """Format seconds to human-readable duration string."""
    total = max(0, int(round(seconds or 0)))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        minutes, secs = divmod(total, 60)
        return f"{minutes}m {secs:02d}s" if secs else f"{minutes}m"
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    return f"{hours}h {minutes:02d}m"


def format_percentage(value, decimals=2):
    """Format a float value as percentage string."""
    if value is None:
        return f"0.{'0' * decimals}%"
    return f"{value * 100:.{decimals}f}%"
