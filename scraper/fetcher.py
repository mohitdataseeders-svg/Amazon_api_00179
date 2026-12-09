import asyncio
import os
import re
from urllib.parse import quote

import httpx

import config


class FetchError(Exception):
    def __init__(self, message, status="error", http_status=None):
        super().__init__(message)
        self.status = status
        self.http_status = http_status


BLOCK_MARKERS = [
    "/errors/validateCaptcha", "Type the characters you see in this image",
    "Geben Sie die Zeichen unten ein", "api-services-support@amazon.com",
    "To discuss automated access to Amazon data please contact",
]
NOT_FOUND_MARKERS = ["Dogs of Amazon", "Looking for something?", "we couldn't find that page",
                     "Suchen Sie bestimmte Informationen?", "Page Not Found"]


def build_scrapedo_url(target_url: str, region: dict, postcode: str | None) -> str:
    params = [
        f"token={config.SCRAPEDO_TOKEN}",
        f"url={quote(target_url, safe='')}",
        "super=true",
        f"geoCode={region['geo']}",
    ]
    if postcode:
        params.append(f"postalcode={quote(postcode.replace(' ', ''), safe='')}")
    if config.FORCE_CURRENCY_COOKIE and region.get("currency"):
        params.append("setCookies=" + quote(f"i18n-prefs={region['currency']}", safe=""))
    return config.SCRAPEDO_BASE + "?" + "&".join(params)


def classify(html_text: str, status_code: int):
    if status_code == 404 or (len(html_text) < 20000 and any(m in html_text for m in NOT_FOUND_MARKERS)):
        return "not_found"
    if any(m in html_text for m in BLOCK_MARKERS) and 'id="productTitle"' not in html_text and "aod-" not in html_text:
        return "blocked"
    if status_code >= 400:
        return "error"
    return "ok"


async def fetch(client: httpx.AsyncClient, target_url: str, region: dict, postcode: str | None,
                expect: str = "pdp", tag: str = "page") -> str:
    if not config.SCRAPEDO_TOKEN:
        raise FetchError("SCRAPEDO_TOKEN is not set in .env", "config_error")
    url = build_scrapedo_url(target_url, region, postcode)
    last = None
    for attempt in range(1, config.MAX_RETRIES + 1):
        try:
            r = await client.get(url, timeout=config.REQUEST_TIMEOUT)
            html_text = r.text
            kind = classify(html_text, r.status_code)
            if kind == "not_found":
                raise FetchError("ASIN page not found on Amazon", "not_found", 404)
            if kind == "ok":
                if expect == "pdp" and "productTitle" not in html_text and 'id="title"' not in html_text:
                    last = FetchError("Page loaded but no product block (possible soft-block)", "blocked", r.status_code)
                else:
                    if config.SAVE_RAW_HTML:
                        os.makedirs(config.RAW_HTML_DIR, exist_ok=True)
                        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", tag)
                        with open(os.path.join(config.RAW_HTML_DIR, f"{safe}.html"), "w", encoding="utf-8") as f:
                            f.write(html_text)
                    return html_text
            else:
                last = FetchError(f"Amazon returned {kind} (HTTP {r.status_code})", kind, r.status_code)
        except FetchError as e:
            if e.status == "not_found":
                raise
            last = e
        except httpx.HTTPError as e:
            last = FetchError(f"Network error: {e.__class__.__name__}", "network_error")
        await asyncio.sleep(1.5 * attempt)
    raise last or FetchError("Unknown fetch error")
