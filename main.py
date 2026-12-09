import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import config
from scraper.regions import REGIONS
from scraper.service import scrape_pdp

client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    client = httpx.AsyncClient(limits=httpx.Limits(max_connections=100, max_keepalive_connections=20))
    yield
    await client.aclose()


app = FastAPI(title="Techdataseeders – Amazon PDP API", version="1.0.0", lifespan=lifespan)


def check_key(x_api_key: str | None):
    if config.API_KEY and x_api_key != config.API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing x-api-key")


HTTP_FOR_STATUS = {"success": 200, "invalid_input": 400, "not_found": 404, "config_error": 500}


@app.get("/")
async def root():
    return {"service": "Amazon PDP API", "endpoints": ["/pdp", "/pdp/batch", "/regions", "/health"]}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/regions")
async def regions():
    return {k: {"marketplace": v["domain"].replace("www.", ""), "default_postcode": v["postcode"],
                "currency": v["currency"], "verified": v["verified"]} for k, v in REGIONS.items()}


@app.get("/pdp")
async def pdp(
    asin: str = Query(..., description="10-character ASIN, e.g. B0CWP7M17B"),
    postcode: str | None = Query(None, description="Delivery postcode / pincode, e.g. 10115"),
    region: str = Query(config.DEFAULT_REGION, description="Marketplace code: de, uk, fr, it, es, us ..."),
    other_sellers: bool | None = Query(None, description="Fetch all other sellers (extra request). Default from .env"),
    x_api_key: str | None = Header(None),
):
    check_key(x_api_key)
    result = await scrape_pdp(client, asin, region, postcode, other_sellers)
    return JSONResponse(result, status_code=HTTP_FOR_STATUS.get(result["status"], 502))


class BatchItem(BaseModel):
    asin: str
    postcode: str | None = None
    region: str | None = None


class BatchRequest(BaseModel):
    items: list[BatchItem] = Field(..., min_length=1)
    other_sellers: bool | None = None


@app.post("/pdp/batch")
async def pdp_batch(req: BatchRequest, x_api_key: str | None = Header(None)):
    check_key(x_api_key)
    if len(req.items) > config.BATCH_MAX_ASINS:
        raise HTTPException(400, f"Max {config.BATCH_MAX_ASINS} ASINs per batch")
    sem = asyncio.Semaphore(config.BATCH_CONCURRENCY)

    async def one(it: BatchItem):
        async with sem:
            return await scrape_pdp(client, it.asin, it.region, it.postcode, req.other_sellers)

    results = await asyncio.gather(*(one(i) for i in req.items))
    ok = sum(1 for r in results if r["status"] == "success")
    return {"total": len(results), "success": ok, "failed": len(results) - ok, "results": results}
