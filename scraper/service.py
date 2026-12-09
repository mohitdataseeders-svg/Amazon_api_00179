import re
import time

import httpx

import config
from .fetcher import fetch, FetchError
from .offers import aod_url, parse_aod, dedupe
from .parser import AmazonPDPParser, missing_fields
from .regions import get_region

ASIN_RX = re.compile(r"^[A-Z0-9]{10}$")


def pdp_url(region: dict, asin: str) -> str:
    prefix = "/-/en" if (config.FORCE_ENGLISH and region.get("en_path")) else ""
    return f"https://{region['domain']}{prefix}/dp/{asin}?th=1&psc=1"


async def scrape_pdp(client: httpx.AsyncClient, asin: str, region_code: str | None, postcode: str | None,
                     other_sellers: bool | None = None) -> dict:
    t0 = time.time()
    asin = (asin or "").strip().upper()
    code, region = get_region(region_code or config.DEFAULT_REGION)
    base = {"asin": asin, "region": code}
    if not ASIN_RX.match(asin):
        return {**base, "status": "invalid_input", "error": "ASIN must be 10 letters/digits, e.g. B0CWP7M17B"}
    if not region:
        return {**base, "status": "invalid_input", "error": f"Unknown region '{region_code}'"}
    postcode = (postcode or region["postcode"]).replace(" ", "")
    want_offers = config.FETCH_OTHER_SELLERS if other_sellers is None else other_sellers

    try:
        html_text = await fetch(client, pdp_url(region, asin), region, postcode, "pdp", f"{code}_{asin}_{postcode}")
    except FetchError as e:
        return {**base, "postcode": postcode, "status": e.status, "error": str(e),
                "took_seconds": round(time.time() - t0, 2)}

    parser = AmazonPDPParser(html_text, asin, code, region, postcode)
    offers, offers_meta, warnings = [], {}, []
    if want_offers:
        try:
            pages = 1
            page = 1
            while page <= pages and page <= config.AOD_MAX_PAGES:
                aod_html = await fetch(client, aod_url(region["domain"], asin, page, config.FORCE_ENGLISH and region.get("en_path")),
                                       region, postcode, "aod", f"{code}_{asin}_{postcode}_aod{page}")
                page_offers, total = parse_aod(aod_html, region.get("currency"))
                if total:
                    offers_meta["total_offers"] = total
                    pages = max(1, (total + 9) // 10)
                offers.extend(page_offers)
                if not page_offers:
                    break
                page += 1
            offers = dedupe(offers)
        except FetchError as e:
            warnings.append(f"other_sellers: {e}")

    data = parser.parse(offers, offers_meta)
    miss = missing_fields(data)
    if not want_offers and "Other Sellers" in miss:
        miss.remove("Other Sellers")
    if "Other Sellers" in miss and (data.get("other_sellers_count") or 0) <= 1:
        miss.remove("Other Sellers")  # product genuinely has no other seller
    return {
        "status": "success",
        "region": code,
        "data": data,
        "quality": {"fields_total": 23, "fields_missing": miss, "warnings": warnings},
        "took_seconds": round(time.time() - t0, 2),
    }
