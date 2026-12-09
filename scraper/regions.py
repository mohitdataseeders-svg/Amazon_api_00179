"""Marketplace settings. Only 'de' is verified right now; the rest are ready for the next phase."""

REGIONS = {
    "de": {"domain": "www.amazon.de", "geo": "de", "postcode": "10115", "currency": "EUR", "en_path": True, "verified": True},
    "uk": {"domain": "www.amazon.co.uk", "geo": "gb", "postcode": "SW1A1AA", "currency": "GBP", "en_path": False, "verified": False},
    "fr": {"domain": "www.amazon.fr", "geo": "fr", "postcode": "75001", "currency": "EUR", "en_path": True, "verified": False},
    "it": {"domain": "www.amazon.it", "geo": "it", "postcode": "00118", "currency": "EUR", "en_path": True, "verified": False},
    "es": {"domain": "www.amazon.es", "geo": "es", "postcode": "28001", "currency": "EUR", "en_path": True, "verified": False},
    "us": {"domain": "www.amazon.com", "geo": "us", "postcode": "10001", "currency": "USD", "en_path": False, "verified": False},
    "ca": {"domain": "www.amazon.ca", "geo": "ca", "postcode": "M5V3L9", "currency": "CAD", "en_path": False, "verified": False},
    "jp": {"domain": "www.amazon.co.jp", "geo": "jp", "postcode": "100-0001", "currency": "JPY", "en_path": True, "verified": False},
    "mx": {"domain": "www.amazon.com.mx", "geo": "mx", "postcode": "06000", "currency": "MXN", "en_path": False, "verified": False},
    "br": {"domain": "www.amazon.com.br", "geo": "br", "postcode": "01001000", "currency": "BRL", "en_path": False, "verified": False},
    "au": {"domain": "www.amazon.com.au", "geo": "au", "postcode": "2000", "currency": "AUD", "en_path": False, "verified": False},
}

ALIASES = {"gb": "uk", "germany": "de", "amazon.de": "de", "com": "us", "co.uk": "uk", "co.jp": "jp"}


def get_region(code: str | None):
    code = (code or "de").strip().lower()
    code = ALIASES.get(code, code)
    return code, REGIONS.get(code)
