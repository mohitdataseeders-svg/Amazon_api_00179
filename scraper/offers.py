"""
Other sellers = Amazon "All Offers Display" (AOD) ajax page.
One extra request per 10 offers. Every field has several fallbacks.
"""
import re

from .utils import clean, node_text, first_text, first_node, parse_price, detect_currency, to_tree

SOLD_BY_RX = r"(Sold by|Verkäufer|Verkauf durch|Vendu par|Venduto da|Vendido por)"
SHIPS_RX = r"(Ships from|Versand|Versender|Expédié par|Spedito da|Enviado desde|Enviado por)"


def aod_url(domain: str, asin: str, page: int = 1, en: bool = True) -> str:
    prefix = "/-/en" if en else ""
    return (f"https://{domain}{prefix}/gp/product/ajax/aodAjaxMain/ref=dp_aod_ALL_mbc?asin={asin}"
            f"&m=&qid=&smid=&sourcecustomerorglistid=&sourcecustomerorglistitemid=&sr=&pc=dp"
            f"&experienceId=aodAjaxMain&pageno={page}")


def _price(node, default_currency):
    for xp in ['.//*[contains(@class,"apex-pricetopay-value")]//span[contains(@class,"a-offscreen")]',
               './/*[contains(@id,"aod-price")]//span[contains(@class,"a-offscreen")]',
               './/*[contains(@class,"a-price") and not(@data-a-strike)]//span[contains(@class,"a-offscreen")]',
               './/*[contains(@id,"aod-price")]//*[contains(@class,"aok-offscreen")]']:
        t = first_text(node, [xp])
        if t and re.search(r"\d", t):
            return parse_price(t, None if detect_currency(t) else default_currency), t
    whole = first_text(node, ['.//*[contains(@id,"aod-price")]//span[contains(@class,"a-price-whole")]',
                              './/span[contains(@class,"a-price-whole")]'])
    if whole:
        frac = first_text(node, ['.//span[contains(@class,"a-price-fraction")]']) or "00"
        sym = first_text(node, ['.//span[contains(@class,"a-price-symbol")]']) or ""
        w = whole if re.search(r"[.,]$", whole) else whole + "."
        t = f"{sym}{w}{frac}"
        return parse_price(t, default_currency), t
    return None, None


def _labeled_value(node, id_part, label_rx):
    """Value next to a 'Ships from' / 'Sold by' label, by id first then by label text."""
    sec = first_node(node, [f'.//*[contains(@id,"{id_part}")]'])
    if sec is not None:
        val = first_text(sec, ['.//a[contains(@class,"a-link-normal")]',
                               './/*[contains(@class,"a-col-right")]//span[contains(@class,"a-size-small")]',
                               './/span[contains(@class,"a-color-base")]'])
        if val:
            return val, sec
        t = node_text(sec) or ""
        t = re.sub(label_rx, "", t, flags=re.I).strip(" :")
        if t:
            return t, sec
    full = node_text(node) or ""
    m = re.search(label_rx + r"\s*:?\s*(.{1,60}?)(?=\s+(?:Sold by|Ships from|Verkäufer|Versand|Customer|Payment|Returns|Rückgaben|\d|$))", full, re.I)
    return (clean(m.group(2)), None) if m else (None, None)


def parse_offer(node, default_currency, is_buy_box=False):
    price, price_txt = _price(node, default_currency)
    condition = first_text(node, ['.//*[@id="aod-offer-heading"]//h5', './/*[contains(@id,"aod-offer-heading")]',
                                  './/*[contains(@class,"aod-offer-heading")]'])
    seller, sold_sec = _labeled_value(node, "aod-offer-soldBy", SOLD_BY_RX)
    ships, _ = _labeled_value(node, "aod-offer-shipsFrom", SHIPS_RX)
    sid = None
    for href in node.xpath('.//a[contains(@href,"seller=")]/@href'):
        m = re.search(r"seller=([A-Z0-9]+)", href)
        if m:
            sid = m.group(1)
            break
    if not sid:
        sid = first_text(node, ['.//input[contains(@name,"merchantID") or contains(@id,"merchantID")]/@value'])
    if seller and re.match(r"^amazon(\.\w+)*$", seller.strip(), re.I) and not sid:
        sid = "AMAZON"
    deliv_node = first_node(node, ['.//*[@data-csa-c-delivery-time]'])
    delivery = None
    if deliv_node is not None:
        delivery = {"price": deliv_node.get("data-csa-c-delivery-price"), "date": deliv_node.get("data-csa-c-delivery-time")}
    else:
        dt = first_text(node, ['.//*[contains(@id,"DELIVERY_BLOCK")]', './/*[contains(@id,"delivery-message")]'])
        delivery = {"text": dt} if dt else None
    rating_txt = first_text(node, ['.//*[contains(@id,"aod-offer-seller-rating")]'])
    if not (price or seller):
        return None
    return {
        "seller_name": seller,
        "seller_id": sid,
        "price": price,
        "currency": detect_currency(price_txt, default_currency),
        "condition": re.sub(r"\s+", " ", condition) if condition else None,
        "ships_from": ships,
        "fulfilled_by_amazon": bool(ships and "amazon" in ships.lower()),
        "delivery": delivery,
        "seller_rating": rating_txt,
        "is_buy_box": is_buy_box,
    }


def parse_aod(html_text: str, default_currency: str | None):
    tree = to_tree(html_text)
    offers = []
    pinned = first_node(tree, ['//*[@id="aod-pinned-offer"]', '//*[contains(@id,"pinned-offer")]'])
    if pinned is not None:
        o = parse_offer(pinned, default_currency, is_buy_box=True)
        if o:
            offers.append(o)
    nodes = tree.xpath('//*[@id="aod-offer"]') or tree.xpath('//*[@id="aod-offer-list"]/div[contains(@class,"aod-information-block")]') \
        or tree.xpath('//*[contains(@class,"aod-information-block") and not(ancestor::*[@id="aod-pinned-offer"])]')
    for n in nodes:
        if pinned is not None and n in pinned.iterancestors():
            continue
        o = parse_offer(n, default_currency)
        if o:
            offers.append(o)
    total = None
    t = first_text(tree, ['//input[@id="aod-total-offer-count"]/@value', '//*[@id="aod-filter-offer-count-string"]',
                          '//*[contains(@id,"aod-total-offer-count")]'])
    if t:
        m = re.search(r"\d+", t)
        total = int(m.group(0)) if m else None
    return offers, total


def dedupe(offers):
    seen, out = set(), []
    for o in offers:
        k = (o.get("seller_id") or o.get("seller_name"), o.get("price"), o.get("condition"))
        if k in seen:
            continue
        seen.add(k)
        out.append(o)
    return out
