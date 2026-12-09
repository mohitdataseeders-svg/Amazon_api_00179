"""
Live check on many ASINs: calls the running API and prints, per field, on how many
products it came back filled. Use this before every client delivery.

  python tools/check_asins.py                       # default ASIN list below
  python tools/check_asins.py asins.txt 10115       # one ASIN per line, postcode
  API_URL=https://your-app.onrender.com python tools/check_asins.py
"""
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scraper.parser import FIELD_MAP  # noqa: E402

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("API_KEY", "")

DEFAULT_ASINS = [  # Philips airfryer family (variations seen on the sample page) - add more categories here
    "B0CWP7M17B", "B0CWP6KQ4D", "B0D9S7R3WK", "B0D9S9Y16Y", "B0D9S94PWM", "B07Y238TDN",
]


def filled(v):
    if isinstance(v, dict):
        return any(filled(x) for k, x in v.items() if k not in ("deliver_to", "raw"))
    return v not in (None, "", [], {})


def main():
    asins = DEFAULT_ASINS
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        asins = [a.strip() for a in open(sys.argv[1]) if a.strip()]
    postcode = sys.argv[2] if len(sys.argv) > 2 else "10115"
    region = os.getenv("REGION", "de")
    headers = {"x-api-key": API_KEY} if API_KEY else {}

    results, counts, ok = [], {k: 0 for k in FIELD_MAP}, 0
    with httpx.Client(timeout=300) as c:
        r = c.post(f"{API_URL}/pdp/batch", headers=headers,
                   json={"items": [{"asin": a, "postcode": postcode, "region": region} for a in asins]})
        r.raise_for_status()
        results = r.json()["results"]
    for res in results:
        if res["status"] != "success":
            print(f"  {res['asin']}: {res['status']} - {res.get('error')}")
            continue
        ok += 1
        d = res["data"]
        for label, key in FIELD_MAP.items():
            if filled(d.get(key)):
                counts[label] += 1
        if res["quality"]["fields_missing"]:
            print(f"  {res['data']['asin']}: missing {res['quality']['fields_missing']}  postcode_applied={d.get('postcode_applied')}")

    print(f"\nSuccess {ok}/{len(asins)}  (postcode {postcode}, region {region})\n")
    print(f"{'Field':40s} filled")
    for label in FIELD_MAP:
        flag = "" if counts[label] == ok else "   <-- check"
        print(f"{label:40s} {counts[label]}/{ok}{flag}")
    out = f"check_{region}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    json.dump(results, open(out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"\nFull JSON saved to {out}")


if __name__ == "__main__":
    main()
