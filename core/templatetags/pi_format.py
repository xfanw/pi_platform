"""PI Platform – small template filters used by home.html and _sidebar.html.

Save as <your_app>/templatetags/pi_format.py (the folder needs an empty __init__.py).
Use in templates with {% load pi_format %}.
"""

from django import template

register = template.Library()


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@register.filter
def money(v):
    """-41066036 -> '-$41,066,036'; None -> '—'."""
    n = _num(v)
    if n is None:
        return "—"
    sign = "-" if n < 0 else ""
    return f"{sign}${abs(round(n)):,.0f}"


@register.filter
def qty(v):
    """36401 -> '36,401'; None -> '—'."""
    n = _num(v)
    if n is None:
        return "—"
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:,.2f}"


@register.filter
def pct(v):
    """0.078 -> '7.8%' (values are fractions 0–1); None -> '—'."""
    n = _num(v)
    if n is None:
        return "—"
    return f"{n * 100:.1f}%"


@register.filter
def acc_class(v, target=0.99):
    """'good' when the accuracy reaches the target, else 'bad'. Empty for None."""
    n, t = _num(v), _num(target)
    if n is None:
        return ""
    return "good" if n >= (t if t is not None else 0.99) else "bad"


@register.filter
def bar_width(v):
    """Audit bar: 90% -> 0 width, 100% -> full width (makes small differences visible)."""
    n = _num(v)
    if n is None:
        return 0
    return max(4, min(100, round((n - 0.90) / 0.10 * 100)))


@register.filter
def in_list(value, csv):
    """{% if cur|in_list:"a,b,c" %} – exact match against a comma-separated list."""
    return value in [s.strip() for s in str(csv).split(",")]
