"""
Historical data from Keepa (same data the keepa.com charts show).

Uses the official Keepa API: https://api.keepa.com/product
  - needs KEEPA_API_KEY in .env (paid Keepa API plan, works on tokens)
  - 1 request = 1 ASIN; buy box history (KEEPA_BUYBOX=true) costs extra tokens

Keepa format notes (used below):
  - time = "Keepa minutes": unix_seconds = (keepa_time + 21564000) * 60
  - csv[i] = flat list [t1, v1, t2, v2, ...]   (or [t, price, shipping, ...] for *_SHIPPING types)
  - prices are in cents (JPY whole yen); -1 = no offer / out of stock
  - rating 45 = 4.5 stars
"""
import os
from datetime import datetime, timezone

import httpx

import config

KEEPA_URL = os.getenv("KEEPA_URL", "https://api.keepa.com/product")

# Amazon region code -> Keepa domain id
KEEPA_DOMAIN = {"us": 1, "uk": 2, "de": 3, "fr": 4, "jp": 5, "ca": 6, "it": 8, "es": 9,
                "in": 10, "mx": 11, "br": 12, "au": 13}

# csv index -> (output key, kind, step)   kind: price | rank | rating | count ; step 3 = has shipping
SERIES = {
    0: ("amazon_price", "price", 2),
    1: ("new_lowest_price", "price", 2),
    2: ("used_lowest_price", "price", 2),
    3: ("sales_rank", "rank", 2),
    4: ("list_price", "price", 2),
    10: ("new_fba_lowest_price", "price", 2),
    7: ("new_fbm_lowest_price_with_shipping", "price", 3),
    18: ("buy_box_price", "price", 3),
    11: ("new_offer_count", "count", 2),
    12: ("used_offer_count", "count", 2),
    16: ("rating", "rating", 2),
    17: ("review_count", "count", 2),
}
STAT_KEYS = {0: "amazon_price", 1: "new_lowest_price", 3: "sales_rank", 4: "list_price", 18: "buy_box_price"}


class KeepaError(Exception):
    pass


def kt_to_dt(t: int) -> datetime:
    return datetime.fromtimestamp((t + 21564000) * 60, tz=timezone.utc)


def _value(raw, kind, currency):
    if raw is None or raw < 0:
        return None  # -1 = no offer / no data
    if kind == "price":
        return float(raw) if currency == "JPY" else round(raw / 100, 2)
    if kind == "rating":
        return round(raw / 10, 1)
    return int(raw)


def _series(arr, kind, step, currency, since: datetime, daily: bool):
    """Flat Keepa array -> [{"date", "value"(, "shipping")}], only points after `since`."""
    if not arr:
        return []
    pts = []
    last_before = None
    for i in range(0, len(arr) - step + 1, step):
        dt = kt_to_dt(arr[i])
        val = _value(arr[i + 1], kind, currency)
        p = {"date": dt, "value": val}
        if step == 3:
            ship = arr[i + 2]
            p["shipping"] = _value(ship, "price", currency) if ship is not None and ship >= 0 else None
            if val is not None and p["shipping"] is not None:
                p["total"] = round(val + p["shipping"], 2)
        if dt < since:
            last_before = p  # value that was valid when the window starts
            continue
        pts.append(p)
    if last_before is not None:  # carry the value at window start so the chart starts correctly
        first = dict(last_before, date=since)
        pts.insert(0, first)
    if daily:
        by_day = {}
        for p in pts:
            by_day[p["date"].strftime("%Y-%m-%d")] = p  # last change of the day wins
        pts = [dict(p, date=d) for d, p in sorted(by_day.items())]
    else:
        pts = [dict(p, date=p["date"].strftime("%Y-%m-%dT%H:%MZ")) for p in pts]
    return pts


def _stat_block(stats, idx, kind, currency):
    def pick(name):
        arr = stats.get(name)
        if not arr or idx >= len(arr):
            return None
        v = arr[idx]
        if isinstance(v, list):  # min/max = [time, value]
            if len(v) < 2 or v[1] is None or v[1] < 0:
                return None
            return {"value": _value(v[1], kind, currency), "date": kt_to_dt(v[0]).strftime("%Y-%m-%d")}
        return _value(v, kind, currency)

    out = {"current": pick("current"), "avg_30d": pick("avg30"), "avg_90d": pick("avg90"),
           "avg_180d": pick("avg180"), "avg_365d": pick("avg365"),
           "lowest_in_period": pick("min"), "highest_in_period": pick("max")}
    return out if any(v is not None for v in out.values()) else None


def parse_keepa_product(p: dict, currency: str, days: int, daily: bool = True) -> dict:
    now = datetime.now(timezone.utc)
    since = datetime.fromtimestamp(now.timestamp() - days * 86400, tz=timezone.utc)
    csv = p.get("csv") or []
    history = {}
    for idx, (key, kind, step) in SERIES.items():
        arr = csv[idx] if idx < len(csv) else None
        history[key] = _series(arr, kind, step, currency, since, daily)

    # sales rank per category (main + sub categories)
    names = {str(c.get("catId")): c.get("name") for c in (p.get("categoryTree") or [])}
    rank_by_cat = []
    for cat_id, arr in (p.get("salesRanks") or {}).items():
        rank_by_cat.append({
            "category_id": cat_id,
            "category": names.get(str(cat_id)),
            "is_main_category": str(cat_id) == str(p.get("salesRankReference")),
            "history": _series(arr, "rank", 2, currency, since, daily),
        })
    rank_by_cat.sort(key=lambda r: not r["is_main_category"])

    stats = p.get("stats") or {}
    stat_out = {}
    for idx, key in STAT_KEYS.items():
        kind = "rank" if idx == 3 else "price"
        b = _stat_block(stats, idx, kind, currency)
        if b:
            stat_out[key] = b
    if stats.get("buyBoxSellerId"):
        stat_out["buy_box_seller_id_now"] = stats.get("buyBoxSellerId")
    if stats.get("outOfStockPercentageInInterval"):
        oos = stats["outOfStockPercentageInInterval"]
        stat_out["amazon_out_of_stock_pct"] = oos[0] if oos and oos[0] >= 0 else None

    bb_sellers = []  # who held the buy box over time (buybox=1)
    bsh = p.get("buyBoxSellerIdHistory") or []
    for i in range(0, len(bsh) - 1, 2):
        try:
            dt = kt_to_dt(int(bsh[i]))
        except (TypeError, ValueError):
            continue
        if dt >= since:
            sid = bsh[i + 1]
            bb_sellers.append({"date": dt.strftime("%Y-%m-%d %H:%M"), "seller_id": None if sid in ("-1", "-2") else sid})

    return {
        "source": "keepa",
        "period_days": days,
        "from": since.strftime("%Y-%m-%d"),
        "to": now.strftime("%Y-%m-%d"),
        "resolution": "daily" if daily else "every_change",
        "currency": currency,
        "tracking_since": kt_to_dt(p["trackingSince"]).strftime("%Y-%m-%d") if p.get("trackingSince") else None,
        "monthly_sold": p.get("monthlySold"),
        "stats": stat_out,
        "history": history,
        "sales_rank_by_category": rank_by_cat,
        "buy_box_seller_history": bb_sellers,
        "tokens_left": None,
    }


async def fetch_keepa_history(client: httpx.AsyncClient, asin: str, region_code: str, currency: str,
                              days: int | None = None, daily: bool | None = None) -> dict:
    if not config.KEEPA_API_KEY:
        raise KeepaError("KEEPA_API_KEY is not set in .env")
    domain = KEEPA_DOMAIN.get(region_code)
    if not domain:
        raise KeepaError(f"Keepa does not support region '{region_code}'")
    days = days or config.KEEPA_DAYS
    daily = config.KEEPA_DAILY if daily is None else daily
    params = {
        "key": config.KEEPA_API_KEY,
        "domain": domain,
        "asin": asin,
        "stats": days,             # avg/min/max over the same period
        "days": days,              # limit history to this many days
        "history": 1,
        "rating": 1,               # rating + review count history
    }
    if config.KEEPA_BUYBOX:
        params["buybox"] = 1       # buy box price + buy box seller history (extra tokens)
    last = None
    for attempt in range(1, config.MAX_RETRIES + 1):
        try:
            r = await client.get(KEEPA_URL, params=params, timeout=config.REQUEST_TIMEOUT)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            last = KeepaError(f"Keepa request failed: {e.__class__.__name__}")
            continue
        if r.status_code == 429 or (data.get("tokensLeft") is not None and data.get("tokensLeft") < 0 and not data.get("products")):
            raise KeepaError(f"Keepa tokens exhausted (refill in {data.get('refillIn', '?')} ms)")
        if data.get("error"):
            raise KeepaError(f"Keepa error: {data['error'].get('message') or data['error']}")
        products = data.get("products") or []
        if not products or not products[0].get("csv") and not products[0].get("title"):
            raise KeepaError("Keepa has no data for this ASIN")
        out = parse_keepa_product(products[0], currency, days, daily)
        out["tokens_left"] = data.get("tokensLeft")
        return out
    raise last or KeepaError("Keepa request failed")
