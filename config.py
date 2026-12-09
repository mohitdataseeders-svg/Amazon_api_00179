import os
from dotenv import load_dotenv

load_dotenv()

SCRAPEDO_TOKEN = os.getenv("SCRAPEDO_TOKEN", "")
SCRAPEDO_BASE = os.getenv("SCRAPEDO_BASE", "https://api.scrape.do/")

DEFAULT_REGION = os.getenv("DEFAULT_REGION", "de")
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "90"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))

# Other sellers (All Offers Display) = extra scrape.do request(s) per ASIN
FETCH_OTHER_SELLERS = os.getenv("FETCH_OTHER_SELLERS", "true").lower() == "true"
AOD_MAX_PAGES = int(os.getenv("AOD_MAX_PAGES", "3"))  # 10 offers per page

# Ask Amazon for English pages + local currency (parser handles German too)
FORCE_ENGLISH = os.getenv("FORCE_ENGLISH", "true").lower() == "true"
FORCE_CURRENCY_COOKIE = os.getenv("FORCE_CURRENCY_COOKIE", "true").lower() == "true"

BATCH_MAX_ASINS = int(os.getenv("BATCH_MAX_ASINS", "50"))
BATCH_CONCURRENCY = int(os.getenv("BATCH_CONCURRENCY", "10"))

API_KEY = os.getenv("API_KEY", "")  # optional: clients send header x-api-key

SAVE_RAW_HTML = os.getenv("SAVE_RAW_HTML", "false").lower() == "true"
RAW_HTML_DIR = os.getenv("RAW_HTML_DIR", "raw_html")
