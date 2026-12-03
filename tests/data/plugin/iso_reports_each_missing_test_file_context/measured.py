def summarize(values: list[int]) -> dict[str, int]:
    """Return basic statistics for a sequence of values."""
    total = sum(values)
    count = len(values)
    return {
        "count": count,
        "total": total,
        "minimum": min(values),
        "maximum": max(values),
    }
