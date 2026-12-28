"""FastAPI app: the /api routes, then the static frontend."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import ROOT, load_config
from backend.deepseek import DeepSeekClient, DeepSeekError, NotConfigured

app = FastAPI(title="petrol_maxxer")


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


# Only frontend/ is served. Keep this last so it does not shadow /api.
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
