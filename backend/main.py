"""FastAPI app: the /api routes, then the static frontend."""

import hashlib
import hmac
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.datastructures import Headers
from starlette.staticfiles import NotModifiedResponse

from backend.config import ROOT, load_config
from backend.deepseek import DeepSeekClient, DeepSeekError, NotConfigured
from backend.prices import PriceError, get_prices, seconds_left_today
from backend.receipt import Extracted, ImageError, read_receipt

app = FastAPI(title="petrol_maxxer")


class Upload(BaseModel):
    image: str  # a data URL; checked in receipt.check_image
    passcode: str = ""


class WrongPasscode(Exception):
    """The passcode is missing or wrong, so nothing is sent to DeepSeek."""


def check_passcode(body: Upload) -> None:
    expected = load_config().passcode
    if expected and not hmac.compare_digest(body.passcode.strip().encode(), expected.encode()):
        raise WrongPasscode


def get_client() -> DeepSeekClient:
    config = load_config()
    # On the public site a key without a passcode would let anyone spend its balance.
    if not config.api_key or (config.hosted and not config.passcode):
        raise NotConfigured
    return DeepSeekClient(config.api_key, config.base_url, config.model)


@app.exception_handler(NotConfigured)
def not_configured(request: Request, error: NotConfigured):
    detail = "Photo reading is turned off here. Enter the numbers manually with Type it in."
    return JSONResponse({"detail": detail}, status_code=503)


@app.exception_handler(WrongPasscode)
def wrong_passcode(request: Request, error: WrongPasscode):
    return JSONResponse({"detail": "That passcode is not right."}, status_code=401)


@app.exception_handler(DeepSeekError)
def upstream_failed(request: Request, error: DeepSeekError):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(PriceError)
def no_prices(request: Request, error: PriceError):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(ImageError)
def bad_image(request: Request, error: ImageError):
    return JSONResponse({"detail": str(error)}, status_code=error.status)


@app.get("/api/prices")
def api_prices(response: Response):
    data = get_prices()
    if not data["stale"]:
        # For Vercel's CDN: its functions cannot write the cache file. Browsers still ask every time.
        response.headers["Cache-Control"] = f"public, max-age=0, s-maxage={seconds_left_today()}"
    return data


@app.post("/api/read-receipt")
def api_read_receipt(body: Upload, client: DeepSeekClient = Depends(get_client)) -> Extracted:
    check_passcode(body)
    return read_receipt(body.image, client)


class FreshFiles(StaticFiles):
    """Makes browsers check for a newer file on every load. An unchanged one is a short 304 reply."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        # Vercel gives every file the same date, so tell versions apart by their contents.
        tag = hashlib.sha256(Path(full_path).read_bytes()).hexdigest()[:32]
        response = FileResponse(full_path, status_code, {"ETag": f'"{tag}"'}, stat_result=stat_result)
        del response.headers["Last-Modified"]
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Only frontend/ is served. Keep this last so it does not shadow /api.
app.mount("/", FreshFiles(directory=ROOT / "frontend", html=True), name="frontend")
