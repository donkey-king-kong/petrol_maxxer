"""FastAPI app: the /api routes, then the static frontend."""

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import ROOT, load_config
from backend.deepseek import DeepSeekClient, DeepSeekError, NotConfigured
from backend.prices import PriceError, get_prices
from backend.promo import parse_promo

app = FastAPI(title="petrol_maxxer")


class PastedText(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


def get_client() -> DeepSeekClient:
    config = load_config()
    if not config.api_key:
        raise NotConfigured
    return DeepSeekClient(config.api_key, config.base_url, config.model)


@app.exception_handler(NotConfigured)
def not_configured(request: Request, error: NotConfigured):
    detail = "AI features are off: add DEEPSEEK_API_KEY to .env. The calculator works without it."
    return JSONResponse({"detail": detail}, status_code=503)


@app.exception_handler(DeepSeekError)
def upstream_failed(request: Request, error: DeepSeekError):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(PriceError)
def no_prices(request: Request, error: PriceError):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.get("/api/prices")
def api_prices():
    # Works without a key: DeepSeek is only the fallback for a changed file layout.
    try:
        client = get_client()
    except NotConfigured:
        client = None
    return get_prices(client)


@app.post("/api/parse-promo")
def api_parse_promo(body: PastedText, client: DeepSeekClient = Depends(get_client)):
    return parse_promo(body.text, client)


# Only frontend/ is served. Keep this last so it does not shadow /api.
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
