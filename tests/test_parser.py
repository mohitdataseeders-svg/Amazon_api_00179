"""
Robustness test: breaks the saved Amazon.de page in the ways Amazon usually changes
its layout and checks that every field is still extracted through the fallbacks.
Run: python tests/test_parser.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scraper.parser import AmazonPDPParser, missing_fields  # noqa: E402
from scraper.regions import get_region  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "samples")
BASE = open(os.path.join(HERE, "sample_B0CWP7M17B.html"), encoding="utf-8").read()
CODE, REGION = get_region("de")

EXPECT = {
    "asin": "B0CWP7M17B", "asp": 9229.55, "mrp": 15174.17, "brand": "PHILIPS", "rating": 4.7,
    "review_count": 5937, "category_bsr.rank": 62, "subcategory_bsr.0.rank": 1,
    "buy_box_seller.seller_name": "Amazon", "availability_status.status": "In Stock",
}


def get(d, path):
    for p in path.split("."):
        d = d[int(p)] if isinstance(d, list) else (d or {}).get(p)
    return d


def run(name, html):
    d = AmazonPDPParser(html, "B0CWP7M17B", CODE, REGION, "10115").parse()
    miss = [m for m in missing_fields(d) if m != "Other Sellers"]  # other sellers come from AOD request
    wrong = {k: get(d, k) for k, v in EXPECT.items() if get(d, k) != v}
    ok = not miss and not wrong and d["product_title"] and len(d["product_images"]) >= 1
    print(f"{'PASS' if ok else 'FAIL'}  {name:55s} missing={miss} wrong={wrong} imgs={len(d['product_images'])}")
    return ok


def drop_elements(html, rx):
    return re.sub(rx, "", html, flags=re.S)


MUTATIONS = {
    "baseline (page as delivered)": lambda h: h,
    "buy-box price JSON removed (DOM price only)": lambda h: h.replace("twister-plus-buying-options-price-data", "x-removed"),
    "New/Used accordion ids renamed": lambda h: h.replace("newAccordionRow", "nwAccRowX").replace("usedAccordionRow", "usdAccRowX"),
    "price JSON + accordion both gone": lambda h: h.replace("twister-plus-buying-options-price-data", "x").replace("newAccordionRow", "nwX"),
    "a-offscreen price text emptied": lambda h: re.sub(r'(<span class="a-offscreen">)[^<]*(</span>)', r"\1\2", h).replace("twister-plus-buying-options-price-data", "x"),
    "image JSON scripts removed (DOM images)": lambda h: h.replace("'colorImages'", "'cImgX'").replace('"colorImages"', '"cImgX"'),
    "title id changed": lambda h: h.replace('id="productTitle"', 'id="productTitleNew"'),
    "bullets block renamed": lambda h: h.replace('id="feature-bullets"', 'id="fb-new"'),
    "product details table -> detail bullets layout": lambda h: h.replace('id="prodDetails"', 'id="prodDetailsOld"').replace(
        "</body>",
        '<div id="detailBullets_feature_div"><ul><li><span class="a-list-item"><span class="a-text-bold">Brand : </span><span>PHILIPS</span></span></li>'
        '<li><span class="a-list-item"><span class="a-text-bold">Best Sellers Rank: </span> #62 in Home &amp; Kitchen (See Top 100 in Home &amp; Kitchen)'
        '<ul><li><span class="a-list-item">#1 in Air Fryers</span></li></ul></span></li></ul></div></body>', 1),
    "German labels (Bestseller-Rang / Marke / Nr.)": lambda h: h.replace('id="prodDetails"', 'id="pdOld"').replace(
        "</body>",
        '<table id="productDetails_detailBullets_sections1"><tr><th>Marke</th><td>PHILIPS</td></tr>'
        '<tr><th>Amazon Bestseller-Rang</th><td><span><span>Nr. 62 in Küche, Haushalt &amp; Wohnen (Siehe Top 100 in Küche, Haushalt &amp; Wohnen)</span><br>'
        '<span>Nr. 1 in Air Fryers</span></span></td></tr></table></body>', 1),
    "rating popover title removed": lambda h: h.replace('id="acrPopover"', 'id="acrPopX"'),
    "seller block old 'merchant-info' layout": lambda h: h.replace("merchantInfoFeature_feature_div", "mifX").replace("merchant-info\"", "x\"").replace(
        'id="newAccordionRow_0"', 'id="newAccordionRow_0"><div id="merchant-info">Sold by Amazon and Fulfilled by Amazon.</div', 1),
}

if __name__ == "__main__":
    results = [run(n, f(BASE)) for n, f in MUTATIONS.items()]
    print(f"\n{sum(results)}/{len(results)} scenarios passed")
    sys.exit(0 if all(results) else 1)
