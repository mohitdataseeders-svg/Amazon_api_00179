import re
from lxml import html as lxml_html

CURRENCY_MAP = {
    "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "$": "USD", "us$": "USD", "usd": "USD",
    "cdn$": "CAD", "ca$": "CAD", "cad": "CAD", "a$": "AUD", "aud": "AUD", "r$": "BRL", "brl": "BRL",
    "¥": "JPY", "￥": "JPY", "jpy": "JPY", "mx$": "MXN", "mxn": "MXN", "₹": "INR", "inr": "INR",
}
ZERO_DECIMAL = {"JPY"}


def clean(text) -> str | None:
    if text is None:
        return None
    if not isinstance(text, str):
        text = text.text_content() if hasattr(text, "text_content") else str(text)
    text = text.replace("‎", "").replace("‏", "").replace("‌", "").replace("\xa0", " ").replace(" ", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def node_text(node) -> str | None:
    """Visible text of a node, without <script>/<style> contents."""
    if node is None:
        return None
    if isinstance(node, str):
        return clean(node)
    parts = []
    for t in node.xpath(".//text()[not(ancestor::script) and not(ancestor::style)]"):
        parts.append(t)
    return clean(" ".join(parts))


def first_text(root, xpaths, min_len=1):
    """Try XPaths in order; return the first non-empty visible text."""
    for xp in xpaths:
        try:
            res = root.xpath(xp)
        except Exception:
            continue
        for r in res:
            txt = node_text(r) if not isinstance(r, str) else clean(r)
            if txt and len(txt) >= min_len:
                return txt
    return None


def first_node(root, xpaths):
    for xp in xpaths:
        try:
            res = root.xpath(xp)
        except Exception:
            continue
        if res:
            return res[0]
    return None


def detect_currency(text: str | None, default: str | None = None) -> str | None:
    if not text:
        return default
    t = text.lower()
    for sym in sorted(CURRENCY_MAP, key=len, reverse=True):
        if sym in t:
            return CURRENCY_MAP[sym]
    return default


def parse_price(text: str | None, currency: str | None = None):
    """'€1.234,56' / '1.234,56 €' / 'INR 9,229.55' / '£12.99' / '¥1,234' -> float"""
    if not text:
        return None
    t = clean(text)
    m = re.search(r"\d[\d.,' \s]*", t or "")
    if not m:
        return None
    num = re.sub(r"[\s']", "", m.group(0)).strip(".,")
    if not num:
        return None
    cur = currency or detect_currency(t)
    last_dot, last_comma = num.rfind("."), num.rfind(",")
    sep = max(last_dot, last_comma)
    if sep == -1:
        value = num
    else:
        decimals = len(num) - sep - 1
        # decimal separator only if 1-2 digits follow and currency has decimals
        if decimals in (1, 2) and cur not in ZERO_DECIMAL:
            int_part = re.sub(r"[.,]", "", num[:sep])
            value = f"{int_part}.{num[sep + 1:]}"
        else:
            value = re.sub(r"[.,]", "", num)
    try:
        return round(float(value), 2)
    except ValueError:
        return None


def parse_int(text: str | None):
    if not text:
        return None
    m = re.search(r"\d[\d.,\s]*", text)
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(0))
    return int(digits) if digits else None


def parse_rating(text: str | None):
    if not text:
        return None
    m = re.search(r"(\d+[.,]?\d*)", text)
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "."))
        return val if 0 <= val <= 5 else None
    except ValueError:
        return None


def to_tree(html_text: str):
    return lxml_html.fromstring(html_text)
