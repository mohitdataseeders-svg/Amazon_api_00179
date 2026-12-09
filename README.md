# Amazon PDP API (Amazon.de first)

FastAPI + scrape.do. Same layout as the HomeDepot / Expedia APIs (.env, config, main, scraper folder).

## Run

```bash
pip install -r requirements.txt
cp .env.example .env          # put the scrape.do token in SCRAPEDO_TOKEN
uvicorn main:app --host 0.0.0.0 --port 8000
```
Render: build `pip install -r requirements.txt`, start `uvicorn main:app --host 0.0.0.0 --port $PORT`.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/pdp?asin=B0CWP7M17B&postcode=10115&region=de` | One product, JSON |
| GET | same + `&other_sellers=false` | Skip the other-sellers request (faster, 1 credit) |
| POST | `/pdp/batch` | Up to 50 ASINs: `{"items":[{"asin":"B0CWP7M17B","postcode":"10115","region":"de"}]}` |
| GET | `/regions` | Marketplaces + default postcodes |
| GET | `/health` | Health check |

`postcode` empty = region default (DE: 10115 Berlin). `region` default = `de`.
Check `data.postcode_applied` – true means Amazon really showed that postcode in the "Deliver to" box.

## The 23 client fields -> JSON keys

| Client field | JSON key |
|---|---|
| ASIN | `asin` |
| Product Title | `product_title` |
| ASP | `asp` (+ `currency`) – Buy Box price, new condition |
| Category BSR | `category_bsr` `{rank, category}` |
| Subcategory BSR | `subcategory_bsr` `[{rank, category}]` |
| Buy Box Seller | `buy_box_seller` `{seller_name, seller_id, ships_from, fulfilled_by_amazon}` |
| Other Sellers | `other_sellers` `[...]` + `other_sellers_count` |
| ASP / Price offered by each seller | `seller_prices` `[{seller_name, seller_id, price, condition, is_buy_box}]` |
| Availability Status | `availability_status` `{status, text, units_left}` |
| Marketplace | `marketplace` |
| Postcode | `postcode` (+ `postcode_applied`) |
| Scraping Date & Time | `scraped_at` (UTC) |
| Product URL | `product_url` |
| Brand | `brand` |
| Product Description | `product_description` |
| Product Images | `product_images` (hi-res URLs) |
| MRP | `mrp` (RRP / UVP / list price) |
| Discount | `discount` `{percent, amount}` |
| Rating | `rating` |
| Review Count | `review_count` |
| Product Variations | `product_variations` `{parent_asin, dimensions, variants[]}` |
| Bullet Points | `bullet_points` |
| Delivery Information | `delivery_information` `{standard, fastest, text, deliver_to}` |

Extra: `category_path`, `lowest_other_offer_price`. Every response has `quality.fields_missing` so QA sees at once if any field came back empty.

## Why fields don't go missing when Amazon changes the page

Each field has a chain: embedded JSON first -> several XPaths/ids -> text/regex. If one layout changes, the next one picks it up.
Labels are matched in English + German (+ FR/IT/ES), and the scraper asks for English pages and EUR (`/-/en/` + `i18n-prefs` cookie).
The buy box is scoped to the **Buy New** box so a Used/Resale price or seller is never taken as ASP.

`python tests/test_parser.py` breaks the saved page in 11 typical ways (price JSON removed, accordion ids renamed, title id changed,
details table switched to bullet layout, German labels, etc.) and checks all fields still come out. Currently 12/12 pass.

## Before giving data to the client

```bash
uvicorn main:app --port 8000          # with real token
python tools/check_asins.py asins.txt 10115
```
Prints per-field fill rate across all ASINs and saves the full JSON. Anything below 100% is flagged.

## Files
```
main.py              FastAPI app
config.py            .env settings
scraper/fetcher.py   scrape.do calls, retries, captcha / not-found detection
scraper/parser.py    PDP parser (all fields + fallbacks)
scraper/offers.py    Other sellers (All Offers Display)
scraper/regions.py   Marketplaces (only DE verified for now)
scraper/service.py   Puts fetch + parse together
tools/check_asins.py Live multi-ASIN check
tests/               Saved page, robustness test, local mock of scrape.do
```
# Amazon_api_00179
