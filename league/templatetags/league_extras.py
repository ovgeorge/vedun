from django import template


register = template.Library()


@register.filter
def pct(p: float | None, decimals: int = 0) -> str:
    if p is None:
        return "—"
    try:
        return f"{p * 100:.{int(decimals)}f}%"
    except (TypeError, ValueError):
        return "—"

