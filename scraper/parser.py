"""
Amazon PDP parser.

Every field is read through a list of strategies (embedded JSON first, then
several XPaths, then text/regex fallbacks). If Amazon changes one layout the
next strategy still picks the value up, so a single DOM change does not blank
a field. Labels are matched in English + German (+ FR/IT/ES/PT) so the parser
keeps working even if the page comes back in the local language.
"""
import json
import re
from datetime import datetime, timezone

from .utils import (clean, node_text, first_text, first_node, parse_price, parse_int,
                    parse_rating, detect_currency, to_tree)

# ---------------------------------------------------------------- label sets
LBL_BSR = ["best sellers rank", "best-sellers rank", "bestseller-rang", "amazon bestseller-rang",
           "classement des meilleures ventes", "posizione nella classifica bestseller",
           "clasificación en los más vendidos", "ranking dos mais vendidos", "売れ筋ランキング",
           "amazon bestsellers rank"]
LBL_BRAND = ["brand", "brand name", "marke", "markenname", "marque", "marca", "manufacturer", "hersteller", "fabricant", "produttore", "fabricante"]
LBL_ASIN = ["asin"]
LBL_MRP = ["rrp", "list price", "uvp", "unverb. preisempf", "was", "prix conseillé", "prezzo consigliato",
           "precio recomendado", "typical price", "statt", "vorher", "m.r.p", "mrp"]

IN_STOCK_WORDS = ["in stock", "auf lager", "en stock", "disponibile", "disponible", "left in stock",
                  "nur noch", "available to ship", "lieferbar", "usually dispatched", "verfügbar"]
OUT_STOCK_WORDS = ["currently unavailable", "nicht verfügbar", "derzeit nicht", "out of stock",
                   "actuellement indisponible", "non disponibile", "no disponible", "indisponível",
                   "unavailable"]


def _norm_label(s):
    s = clean(s) or ""
    s = s.replace("‏", "").replace("‎", "")
    return re.sub(r"[\s:‏‎]+$", "", s).strip(" :").lower()


class AmazonPDPParser:
    def __init__(self, html_text: str, asin: str, region_code: str, region: dict, postcode: str | None):
        self.raw = html_text
        self.tree = to_tree(html_text)
        self.asin = asin
        self.region_code = region_code
        self.region = region
        self.postcode = postcode
        self.domain = region["domain"]
        self.default_currency = region.get("currency")
        self._details = None
        self._buybox = None
        self._buying_options = None

    # ------------------------------------------------------------- helpers
    @property
    def buybox(self):
        """Root of the *Buy New* buy box (pages with New/Used accordion have several)."""
        if self._buybox is None:
            node = first_node(self.tree, [
                '//*[@id="newAccordionRow_0"]',
                '//*[starts-with(@id,"newAccordionRow")]',
                '//*[@id="qualifiedBuybox"]',
                '//*[@id="buybox"]',
                '//*[@id="desktop_buybox"]',
                '//*[@id="rightCol"]',
            ])
            self._buybox = node if node is not None else self.tree
        return self._buybox

    def details(self):
        """label -> (text, node) from every product-information table/list on the page."""
        if self._details is not None:
            return self._details
        d = {}

        def put(label, val_node):
            lab = _norm_label(node_text(label) if not isinstance(label, str) else label)
            if not lab or val_node is None:
                return
            txt = node_text(val_node)
            if txt and lab not in d:
                d[lab] = (txt, val_node)

        for tr in self.tree.xpath(
                '//*[@id="prodDetails"]//tr | //table[contains(@id,"productDetails")]//tr'
                ' | //*[@id="technicalSpecifications_feature_div"]//tr | //*[@id="tech"]//tr'):
            th = tr.xpath('./th')
            td = tr.xpath('./td')
            if th and td:
                put(th[0], td[0])
            elif len(td) >= 2:
                put(td[0], td[1])
        for li in self.tree.xpath('//*[@id="detailBullets_feature_div"]//li | //*[@id="detailBulletsWrapper_feature_div"]//li'
                                  ' | //*[contains(@id,"detailBullets")]//ul/li'):
            bold = li.xpath('.//span[contains(@class,"a-text-bold")]')
            if bold:
                lab = node_text(bold[0])
                full = node_text(li) or ""
                val = full[len(lab):].strip(" :") if lab and full.startswith(lab) else full
                lab_n = _norm_label(lab)
                if lab_n and val and lab_n not in d:
                    d[lab_n] = (val, li)
        for tr in self.tree.xpath('//*[@id="productOverview_feature_div"]//tr | //*[contains(@id,"poExpander")]//tr'):
            tds = tr.xpath('./td')
            if len(tds) >= 2:
                put(tds[0], tds[1])
        self._details = d
        return d

    def detail(self, labels):
        d = self.details()
        for lab in labels:
            if lab in d:
                return d[lab]
        for lab in labels:  # contains-match
            for k, v in d.items():
                if k.startswith(lab):
                    return v
        return None, None

    def buying_options(self):
        """twister-plus JSON that holds the exact buy-box prices: {NEW:{...}, USED:{...}}."""
        if self._buying_options is not None:
            return self._buying_options
        out = {}
        for node in self.tree.xpath('//*[contains(@class,"twister-plus-buying-options-price-data")]'):
            try:
                data = json.loads(node.text_content())
            except Exception:
                continue
            for group in data.values():
                for opt in group if isinstance(group, list) else []:
                    typ = (opt.get("buyingOptionType") or "NEW").upper()
                    out.setdefault(typ, opt)
        self._buying_options = out
        return out

    @staticmethod
    def price_text_from(node):
        """Text of an .a-price node, trying all three ways Amazon renders it."""
        if node is None:
            return None
        off = first_text(node, ['.//span[@class="a-offscreen"]', './/span[contains(@class,"a-offscreen")]'])
        if off and re.search(r"\d", off):
            return off
        whole = first_text(node, ['.//span[contains(@class,"a-price-whole")]'])
        if whole:
            frac = first_text(node, ['.//span[contains(@class,"a-price-fraction")]']) or ""
            sym = first_text(node, ['.//span[contains(@class,"a-price-symbol")]']) or ""
            w = whole if re.search(r"[.,]$", whole) or not frac else whole + "."
            return f"{sym}{w}{frac}"
        aok = first_text(node, ['.//span[contains(@class,"aok-offscreen")]'])
        if aok and re.search(r"\d", aok):
            return aok
        t = node_text(node)
        return t if t and re.search(r"\d", t) else None

    def _price_by_xpaths(self, root, xpaths):
        for xp in xpaths:
            try:
                nodes = root.xpath(xp)
            except Exception:
                continue
            for n in nodes:
                txt = self.price_text_from(n) if not isinstance(n, str) else clean(n)
                val = parse_price(txt, self.default_currency if not detect_currency(txt) else None)
                if val is not None and val > 0:
                    return val, txt
        return None, None

    # --------------------------------------------------------------- fields
    def page_asin(self):
        return (first_text(self.tree, [
            '//input[@id="ASIN"]/@value', '//input[@name="ASIN"]/@value',
            '//*[@data-asin and @id="averageCustomerReviews"]/@data-asin',
            '//*[@id="title_feature_div"]/@data-csa-c-asin',
        ]) or self._re(r'"currentAsin"\s*:\s*"([A-Z0-9]{10})"') or self.asin)

    def title(self):
        t = first_text(self.tree, [
            '//*[@id="productTitle"]', '//*[@id="title"]', '//*[@id="ebooksProductTitle"]',
            '//h1[contains(@id,"title")]', '//meta[@name="title"]/@content',
        ])
        if t and " : Amazon." in t:
            t = t.split(" : Amazon.")[0]
        return t

    def asp(self):
        """Actual selling price of the Buy Box (new) offer."""
        bo = self.buying_options()
        opt = bo.get("NEW") or (next(iter(bo.values())) if bo else None)
        if opt and opt.get("priceAmount"):
            return float(opt["priceAmount"]), opt.get("displayPrice"), opt.get("currencySymbol")
        bb = self.buybox
        val, txt = self._price_by_xpaths(bb, [
            './/*[contains(@class,"priceToPay")]',
            './/*[contains(@class,"apexPriceToPay")]',
            './/*[@id="corePrice_feature_div"]//*[contains(@class,"a-price") and not(@data-a-strike)]',
            './/*[@id="price_inside_buybox"]',
            './/*[@id="newBuyBoxPrice"]',
        ])
        if val is None:
            val, txt = self._price_by_xpaths(self.tree, [
                '//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"priceToPay")]',
                '//*[@id="corePrice_desktop"]//*[contains(@class,"apexPriceToPay")]',
                '//*[@id="corePrice_feature_div"]//*[contains(@class,"a-price") and not(@data-a-strike)]',
                '//*[@id="apex_desktop"]//*[contains(@class,"a-price") and not(@data-a-strike)]',
                '//*[@id="priceblock_dealprice"]', '//*[@id="priceblock_ourprice"]', '//*[@id="priceblock_saleprice"]',
                '//*[@id="kindle-price"]', '//*[@id="price"]',
                '//input[@id="twister-plus-price-data-price"]/@value',
            ])
        return val, txt, None

    def currency(self, price_text=None, symbol=None):
        return (detect_currency(symbol) or detect_currency(price_text)
                or detect_currency(first_text(self.tree, ['//span[contains(@class,"a-price-symbol")]']))
                or self.default_currency)

    def mrp(self):
        bb = self.buybox
        xps = [
            './/*[contains(@class,"basisPrice")]//*[@data-a-strike="true"]',
            './/*[contains(@class,"basisPrice")]//*[contains(@class,"a-price")]',
            './/*[@data-a-strike="true"]',
            './/*[contains(@class,"a-text-price")]',
        ]
        val, txt = self._price_by_xpaths(bb, xps)
        if val is None:
            val, txt = self._price_by_xpaths(self.tree, [
                '//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"basisPrice")]//*[contains(@class,"a-price")]',
                '//*[@id="corePrice_desktop"]//*[@data-a-strike="true"]',
                '//*[@id="listPrice"]', '//*[@id="priceblock_listprice"]',
                '//*[contains(@class,"priceBlockStrikePriceString")]',
            ])
        if val is None:  # text fallback: "RRP: €129,99"
            txt_all = node_text(first_node(self.tree, ['//*[@id="corePriceDisplay_desktop_feature_div"]', '//*[@id="corePrice_desktop"]']))
            if txt_all:
                m = re.search(r"(?:" + "|".join(re.escape(x) for x in LBL_MRP) + r")\.?:?\s*([^\s\d]{0,4}\s?\d[\d.,]*\s?[^\s\d]{0,3})", txt_all, re.I)
                if m:
                    val = parse_price(m.group(1), self.default_currency)
        return val

    def discount(self, asp, mrp):
        pct_txt = first_text(self.buybox, ['.//*[contains(@class,"savingsPercentage")]',
                                           './/*[contains(@class,"savingPriceOverride")]']) \
            or first_text(self.tree, ['//*[@id="corePriceDisplay_desktop_feature_div"]//*[contains(@class,"savingsPercentage")]',
                                      '//*[@id="regularprice_savings"]', '//*[@id="dealprice_savings"]'])
        pct = None
        if pct_txt:
            m = re.search(r"(\d{1,2})\s*%", pct_txt)
            if m:
                pct = int(m.group(1))
        amount = None
        if asp and mrp and mrp > asp:
            amount = round(mrp - asp, 2)
            if pct is None:
                pct = round((mrp - asp) / mrp * 100)
        if pct is None and amount is None:
            return None
        return {"percent": pct, "amount": amount, "text": pct_txt}

    def bsr(self):
        txt, node = self.detail(LBL_BSR)
        if not txt:
            m = re.search(r"(?:Best Sellers Rank|Bestseller-Rang)\s*:?\s*(.{5,400}?)(?:Date First|Im Angebot|Customer Reviews|Kundenrezensionen|ASIN|$)",
                          node_text(self.tree.xpath('//body')[0]) or "", re.I)
            txt = m.group(1) if m else None
        if not txt:
            return None, []
        parts = []
        if node is not None:
            parts = [node_text(li) for li in node.xpath('.//li') if node_text(li)]
        if len(parts) <= 1:
            parts = [txt]
        ranks = []
        rx = re.compile(
            r"(?:#|Nr\.?\s*|n\.\s*|nº\s*|n°\s*|No\.\s*)?(\d[\d.,\s]*?)\s+(?:in|en|dans|em|de)\s+(.+?)"
            r"(?=\s*\(\s*(?:See|Siehe|Voir|Visualizza|Ver|Alle|Top)|\s+(?:#|Nr\.?\s*|n\.\s*|nº\s*|n°\s*)?\d[\d.,]*\s+(?:in|en|dans|em|de)\s|$)",
            re.I)
        for p in parts:
            p = re.sub(r"\(\s*(?:See|Siehe|Voir|Visualizza|Ver|Alle|Top)[^)]*\)", " ", p)
            for m in rx.finditer(p):
                rank = parse_int(m.group(1))
                cat = clean(m.group(2).strip(" .,;"))
                if rank and cat:
                    ranks.append({"rank": rank, "category": cat})
            for m in re.finditer(r"(\d[\d,]*)位\s*([^\d(（]+)", p):  # JP
                ranks.append({"rank": parse_int(m.group(1)), "category": clean(m.group(2))})
        seen, uniq = set(), []
        for r in ranks:
            k = (r["rank"], r["category"])
            if k not in seen:
                seen.add(k)
                uniq.append(r)
        if not uniq:
            return {"rank": None, "category": None, "raw": txt}, []
        return uniq[0], uniq[1:]

    def buy_box_seller(self):
        bb = self.buybox
        name = first_text(bb, [
            './/*[@id="sellerProfileTriggerId"]',
            './/*[contains(@data-csa-c-slot-id,"merchant-info")]//*[contains(@class,"offer-display-feature-text-message")]',
            './/*[@id="merchantInfoFeature_feature_div"]//*[contains(@class,"offer-display-feature-text-message")]',
            './/*[@id="merchantInfoFeature_feature_div"]//*[contains(@class,"offer-display-feature-text")]',
            './/*[@id="tabular-buybox"]//*[contains(@class,"tabular-buybox-text") and (preceding::*[1][contains(.,"Sold by") or contains(.,"Verkäufer")])]',
        ])
        if not name:
            mi = first_text(bb, ['.//*[@id="merchant-info"]', '//*[@id="merchant-info"]'])
            if mi:
                m = re.search(r"(?:Sold by|Verkauf durch|Verkäufer:?|Vendu par|Venduto da|Vendido por)\s+(.+?)(?:\s+and\s|\s+und\s|\s+et\s|\s+e\s|\s+y\s|\.|$)", mi, re.I)
                name = clean(m.group(1)) if m else None
        label = first_text(bb, ['.//*[@id="merchantInfoFeature_feature_div"]//*[contains(@class,"offer-display-feature-label")]',
                                './/*[contains(@data-csa-c-slot-id,"merchant-info")]/preceding-sibling::*[1]']) or ""
        ships = first_text(bb, [
            './/*[contains(@data-csa-c-slot-id,"fulfiller-info")]//*[contains(@class,"offer-display-feature-text-message")]',
            './/*[@id="fulfillerInfoFeature_feature_div"]//*[contains(@class,"offer-display-feature-text-message")]',
            './/*[@id="fulfillerInfoFeature_feature_div"]//*[contains(@class,"offer-display-feature-text")]',
        ])
        if not ships and re.search(r"shipper|versender|expéditeur|spedizione|remitente", label, re.I):
            ships = name
        if not ships:
            mi = first_text(bb, ['.//*[@id="merchant-info"]']) or ""
            if re.search(r"(Fulfilled|Dispatched|Versand) (by|durch) Amazon", mi, re.I):
                ships = "Amazon"
        sid = first_text(bb, ['.//input[@name="merchantID"]/@value', './/input[@id="merchantID"]/@value'])
        if not sid:
            href = first_text(bb, ['.//*[@id="sellerProfileTriggerId"]/@href',
                                   './/a[contains(@href,"seller=")]/@href'])
            if href:
                m = re.search(r"seller=([A-Z0-9]+)", href)
                sid = m.group(1) if m else None
        if not sid:
            sid = self._re(r'"merchantId"\s*:\s*"([A-Z0-9]{10,})"')
        if not name and not sid:
            return None
        return {"seller_name": name, "seller_id": sid, "ships_from": ships,
                "fulfilled_by_amazon": bool(ships and "amazon" in ships.lower())}

    def availability(self):
        txt = first_text(self.buybox, [
            './/*[@id="availability"]//span[normalize-space()]',
            './/*[@id="availability"]',
            './/*[@id="outOfStock"]//span[normalize-space()]',
        ]) or first_text(self.tree, [
            '//*[@id="availabilityInsideBuyBox_feature_div"]//*[@id="availability"]',
            '//*[@id="availability"]//span[normalize-space()]', '//*[@id="availability"]',
            '//*[@id="outOfStock"]', '//*[@id="almAvailability_feature_div"]',
        ])
        if txt and txt.startswith("{"):
            txt = None
        low = (txt or "").lower()
        if any(w in low for w in OUT_STOCK_WORDS):
            status = "Out of Stock"
        elif any(w in low for w in IN_STOCK_WORDS):
            status = "In Stock"
        elif self.tree.xpath('//*[@id="add-to-cart-button" or @name="submit.add-to-cart"]'):
            status = "In Stock"
        else:
            status = "Unknown" if txt else "Out of Stock"
        left = None
        m = re.search(r"(?:only|nur noch|plus que|solo|sólo|apenas)\s+(\d+)", low)
        if m:
            left = int(m.group(1))
        return {"status": status, "text": txt, "units_left": left}

    def brand(self):
        b = first_text(self.tree, ['//*[@id="bylineInfo"]', '//a[@id="bylineInfo"]',
                                   '//*[@id="bylineInfo_feature_div"]//a', '//*[@id="brand"]'])
        if b:
            b = re.sub(r"^(Visit the|Besuche den|Besuchen Sie den|Visitez la boutique|Visita lo Store di|Visita la tienda de|Brand|Marke|Marque|Marca)\s*:?\s*", "", b, flags=re.I)
            b = re.sub(r"\s*(Store|-Store|Shop|Boutique)$", "", b, flags=re.I).strip()
        if not b:
            b, _ = self.detail(LBL_BRAND)
        if not b:
            b = self._re(r'"brand"\s*:\s*"([^"]{1,80})"')
        return clean(b)

    def bullet_points(self):
        for xp in ['//*[@id="feature-bullets"]//li//span[contains(@class,"a-list-item")]',
                   '//*[@id="feature-bullets"]//li',
                   '//*[@id="featurebullets_feature_div"]//li',
                   '//*[@id="productFactsDesktopExpander"]//li',
                   '//*[@id="pqv-feature-bullets"]//li']:
            items = [node_text(n) for n in self.tree.xpath(xp)]
            items = [i for i in items if i and not re.match(r"^(›\s*)?(See more product details|Weitere Produktdetails)", i, re.I)]
            if items:
                out = []
                for i in items:
                    if i not in out:
                        out.append(i)
                return out
        return []

    def description(self):
        d = first_text(self.tree, [
            '//*[@id="productDescription"]',
            '//*[@id="productDescription_feature_div"]//*[contains(@class,"a-section")]',
            '//*[@id="bookDescription_feature_div"]//*[contains(@class,"a-expander-content")]',
            '//*[@id="bookDescription_feature_div"]',
            '//*[@id="pqv-description"]',
            '//*[@id="editorialReviews_feature_div"]//*[contains(@class,"a-section")]',
        ], min_len=15)
        if d:
            return re.sub(r"^(Product description|Produktbeschreibung|Description du produit|Descrizione prodotto|Descripción del producto)\s*", "", d, flags=re.I)
        aplus = first_node(self.tree, ['//*[@id="aplus"]', '//*[@id="aplus_feature_div"]', '//*[@id="aplusBrandStory_feature_div"]'])
        if aplus is not None:
            parts = []
            skip = ('not(ancestor::table) and not(ancestor::*[contains(@class,"brand-story")])'
                    ' and not(ancestor::*[contains(@class,"comparison")]) and not(ancestor::*[contains(@class,"nav-carousel")])')
            for n in aplus.xpath(f'(.//h1|.//h2|.//h3|.//h4|.//h5|.//p|.//li)[{skip}]'):
                t = node_text(n)
                if t and t not in parts and len(t) > 2 and not re.match(r"^(From the manufacturer|Vom Hersteller|Previous page|Next page)$", t, re.I):
                    parts.append(t)
            joined = " | ".join(parts)
            if len(joined) > 40:
                return joined
        return first_text(self.tree, ['//meta[@name="description"]/@content'])

    def images(self):
        imgs = []
        # 1) full gallery of the current ASIN: 'colorImages': { 'initial': [...] }  (plain JSON or A.$.parseJSON('...'))
        m = re.search(r"'colorImages'\s*:\s*\{\s*'initial'\s*:\s*", self.raw)
        if m:
            rest = self.raw[m.end():]
            try:
                if rest.startswith("A.$.parseJSON('") or rest.startswith("jQuery.parseJSON('"):
                    body = rest[rest.index("('") + 2:]
                    end = re.search(r"(?<!\\)'\s*\)", body).start()
                    lst = json.loads(body[:end].replace("\\'", "'"))
                else:
                    lst, _ = json.JSONDecoder().raw_decode(rest)
                imgs = [im.get("hiRes") or im.get("large") for im in lst]
            except Exception:
                imgs = []
        # 2) variation image map: "colorImages":{"<variant>":[...]} -> pick the landing variant
        if not imgs:
            landing = self._re(r'"landingAsinColor"\s*:\s*"([^"]*)"')
            i = self.raw.find('"colorImages":{')
            if i != -1:
                try:
                    data, _ = json.JSONDecoder().raw_decode(self.raw[i + len('"colorImages":'):])
                    lst = data.get(landing) if landing in data else next(iter(data.values()), [])
                    imgs = [im.get("hiRes") or im.get("large") for im in lst or []]
                except Exception:
                    imgs = []
        # 3) DOM fallbacks
        if not imgs:
            main = first_text(self.tree, ['//*[@id="landingImage"]/@data-old-hires', '//*[@id="imgBlkFront"]/@src',
                                          '//*[@id="ebooksImgBlkFront"]/@src', '//*[@id="main-image"]/@src'])
            dyn = first_text(self.tree, ['//*[@id="landingImage"]/@data-a-dynamic-image'])
            if main:
                imgs.append(main)
            elif dyn:
                try:
                    imgs.append(list(json.loads(dyn).keys())[-1])
                except Exception:
                    pass
            for th in self.tree.xpath('//*[@id="altImages"]//li[contains(@class,"imageThumbnail")]//img/@src'):
                imgs.append(re.sub(r"\._[^.]+_\.", "._AC_SL1500_.", th))
        out = []
        for u in imgs:
            if u and u not in out:
                out.append(u)
        return out

    def rating(self):
        t = first_text(self.tree, ['//*[@id="acrPopover"]/@title',
                                   '//*[@id="averageCustomerReviews"]//span[contains(@class,"a-icon-alt")]',
                                   '//*[@data-hook="rating-out-of-text"]',
                                   '//i[contains(@class,"a-icon-star")]/span'])
        if not t:
            t, _ = self.detail(["customer reviews", "kundenrezensionen", "durchschnittliche kundenbewertung", "avis des clients"])
        return parse_rating(t)

    def review_count(self):
        t = first_text(self.tree, ['//*[@id="acrCustomerReviewText"]', '//*[@id="acrCustomerReviewLink"]',
                                   '//*[@data-hook="total-review-count"]'])
        return parse_int(t)

    def variations(self):
        out = []
        disp = self._re_json(r'"dimensionValuesDisplayData"\s*:\s*(\{[^{}]*\})')
        dims = self._re_json(r'"dimensions"\s*:\s*(\[[^\]]*\])') or []
        parent = self._re(r'"parentAsin"\s*:\s*"([A-Z0-9]{10})"')
        current = self._re(r'"currentAsin"\s*:\s*"([A-Z0-9]{10})"') or self.asin
        if isinstance(disp, dict) and disp:
            for asin, vals in disp.items():
                vals = vals if isinstance(vals, list) else [vals]
                names = dims if len(dims) == len(vals) else [f"dimension_{i + 1}" for i in range(len(vals))]
                out.append({"asin": asin, "attributes": dict(zip(names, vals)), "is_selected": asin == current})
        if not out:
            for li in self.tree.xpath('//*[@id="twister"]//li[@data-defaultasin or @data-asin] | //*[@id="twister-plus-inline-twister"]//li[@data-asin or @data-csa-c-item-id]'):
                a = li.get("data-defaultasin") or li.get("data-asin") or (li.get("data-csa-c-item-id") or "").split(":")[0]
                if not re.match(r"^[A-Z0-9]{10}$", a or ""):
                    continue
                val = clean(li.get("title") or "") or node_text(li)
                if val:
                    val = re.sub(r"^(Click to select|Klicken Sie, um)\s*", "", val)
                out.append({"asin": a, "attributes": {"value": val}, "is_selected": a == current})
        return {"parent_asin": parent, "dimensions": dims, "variants": out} if out or parent else None

    def delivery(self):
        bb = self.buybox

        def slot(kind):
            n = first_node(bb, [f'.//*[contains(@id,"{kind}_DELIVERY_MESSAGE")]'])
            if n is None:
                return None
            span = first_node(n, ['.//*[@data-csa-c-delivery-time]'])
            res = {"text": node_text(n)}
            if span is not None:
                pr = span.get("data-csa-c-delivery-price") or ""
                res["price"] = pr if re.search(r"\d|free|kostenlos|gratuit|gratis|grátis", pr, re.I) else None
                res["date"] = span.get("data-csa-c-delivery-time")
                cut = span.get("data-csa-c-delivery-cutoff")
                if cut:
                    res["cutoff"] = cut
            return res

        primary, fastest = slot("PRIMARY"), slot("SECONDARY")
        text = first_text(bb, ['.//*[@id="mir-layout-DELIVERY_BLOCK"]', './/*[@id="deliveryBlockMessage"]',
                               './/*[@id="delivery-message"]', './/*[@id="ddmDeliveryMessage"]']) \
            or first_text(self.tree, ['//*[@id="mir-layout-DELIVERY_BLOCK"]', '//*[@id="deliveryBlockMessage"]',
                                      '//*[@id="delivery-message"]', '//*[@id="ddmDeliveryMessage"]'])
        if not (primary or fastest or text):
            return None
        return {"standard": primary, "fastest": fastest, "text": text}

    def deliver_to(self):
        return first_text(self.tree, ['//*[@id="glow-ingress-line2"]', '//*[@id="contextualIngressPtLabel_deliveryShortLine"]',
                                      '//*[@id="nav-global-location-slot"]'])

    def other_sellers_summary(self):
        t = first_text(self.tree, ['//*[@id="dynamic-aod-ingress-box"]', '//*[@id="olpLinkWidget_feature_div"]//*[contains(@class,"a-section")]',
                                   '//*[@id="aod-ingress-link"]', '//*[@id="olp_feature_div"]', '//*[@id="mbc"]'])
        if not t:
            return None
        cnt = None
        m = re.search(r"\((\d+)\)", t) or re.search(r"(\d+)\s+(?:offers|Angebote|offres|offerte|ofertas)", t, re.I)
        if m:
            cnt = int(m.group(1))
        low = None
        m = re.search(r"(?:from|ab|à partir de|da|desde)\s+([^\s\d]{0,4}\s?\d[\d.,]*(?:\s?€)?)", t, re.I)
        if m:
            low = parse_price(m.group(1), self.default_currency)
        return {"count": cnt, "lowest_price": low, "text": t}

    def breadcrumb(self):
        items = [node_text(a) for a in self.tree.xpath('//*[@id="wayfinding-breadcrumbs_feature_div"]//li//a')]
        return [i for i in items if i]

    def canonical(self):
        u = first_text(self.tree, ['//link[@rel="canonical"]/@href'])
        return u or f"https://{self.domain}/dp/{self.asin}"

    # ------------------------------------------------------------ util
    def _re(self, pattern):
        m = re.search(pattern, self.raw)
        return m.group(1) if m else None

    def _re_json(self, pattern):
        s = self._re(pattern)
        if not s:
            return None
        try:
            return json.loads(s)
        except Exception:
            return None

    # ------------------------------------------------------------ output
    def parse(self, offers=None, offers_meta=None):
        asp, asp_txt, sym = self.asp()
        cur = self.currency(asp_txt, sym)
        mrp = self.mrp()
        if mrp is not None and asp is not None and mrp <= asp:
            mrp = None
        cat_bsr, sub_bsr = self.bsr()
        bb_seller = self.buy_box_seller()
        avail = self.availability()
        if asp is None and avail["status"] == "In Stock" and not bb_seller:
            avail["status"] = "Unknown"
        deliver_to = self.deliver_to()
        summary = self.other_sellers_summary()

        seller_prices = []
        if bb_seller and asp is not None:
            seller_prices.append({"seller_name": bb_seller.get("seller_name"), "seller_id": bb_seller.get("seller_id"),
                                  "price": asp, "currency": cur, "condition": "New", "is_buy_box": True})
        others = []
        for o in offers or []:
            if o.get("is_buy_box"):
                continue
            if bb_seller and o.get("seller_id") and o.get("seller_id") == bb_seller.get("seller_id") \
                    and o.get("price") == asp and (o.get("condition") or "").lower().startswith(("new", "neu")):
                continue
            others.append(o)
            seller_prices.append({"seller_name": o.get("seller_name"), "seller_id": o.get("seller_id"),
                                  "price": o.get("price"), "currency": o.get("currency") or cur,
                                  "condition": o.get("condition"), "is_buy_box": False})

        data = {
            "asin": self.page_asin(),
            "product_title": self.title(),
            "asp": asp,
            "currency": cur,
            "category_bsr": cat_bsr,
            "subcategory_bsr": sub_bsr,
            "buy_box_seller": bb_seller,
            "other_sellers": others,
            "other_sellers_count": (offers_meta or {}).get("total_offers") or (summary or {}).get("count"),
            "seller_prices": seller_prices,
            "availability_status": avail,
            "marketplace": self.domain.replace("www.", ""),
            "postcode": self.postcode,
            "scraped_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "product_url": self.canonical(),
            "brand": self.brand(),
            "product_description": self.description(),
            "product_images": self.images(),
            "mrp": mrp,
            "discount": self.discount(asp, mrp),
            "rating": self.rating(),
            "review_count": self.review_count(),
            "product_variations": self.variations(),
            "bullet_points": self.bullet_points(),
            "delivery_information": {
                **(self.delivery() or {}),
                "deliver_to": deliver_to,
            },
            "category_path": self.breadcrumb(),
            "lowest_other_offer_price": (summary or {}).get("lowest_price"),
        }
        pc_ok = bool(self.postcode and deliver_to and self.postcode.replace(" ", "") in deliver_to.replace(" ", ""))
        data["postcode_applied"] = pc_ok
        return data


# The 23 client fields -> JSON key (used for the missing-field report)
FIELD_MAP = {
    "ASIN": "asin", "Product Title": "product_title", "ASP": "asp", "Category BSR": "category_bsr",
    "Subcategory BSR": "subcategory_bsr", "Buy Box Seller": "buy_box_seller", "Other Sellers": "other_sellers",
    "ASP / Price offered by each seller": "seller_prices", "Availability Status": "availability_status",
    "Marketplace": "marketplace", "Postcode": "postcode", "Scraping Date & Time": "scraped_at",
    "Product URL": "product_url", "Brand": "brand", "Product Description": "product_description",
    "Product Images": "product_images", "MRP": "mrp", "Discount": "discount", "Rating": "rating",
    "Review Count": "review_count", "Product Variations": "product_variations", "Bullet Points": "bullet_points",
    "Delivery Information": "delivery_information",
}


def missing_fields(data: dict):
    miss = []
    for label, key in FIELD_MAP.items():
        v = data.get(key)
        if key == "delivery_information":
            v = {k: x for k, x in (v or {}).items() if k != "deliver_to" and x}
        if key == "category_bsr" and isinstance(v, dict) and v.get("rank") is None:
            v = None
        if v in (None, "", [], {}):
            miss.append(label)
    return miss
