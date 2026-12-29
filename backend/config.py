"""Settings from the environment and .env."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER_KEY = "your-deepseek-api-key-here"
# Set by the host when this runs on Vercel, where anyone can reach it.
HOSTED = ("VERCEL", "VERCEL_ENV", "AWS_LAMBDA_FUNCTION_NAME")


@dataclass(frozen=True)
class Config:
    api_key: str | None
    base_url: str
    model: str
    passcode: str | None  # needed to read receipt photos
    hosted: bool


def load_config() -> Config:
    load_dotenv(ROOT / ".env")
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    return Config(
        api_key=key if key and key != PLACEHOLDER_KEY else None,
        base_url=os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com",
        model=os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
        passcode=os.getenv("RECEIPT_PASSCODE", "").strip() or None,
        hosted=any(os.getenv(name) for name in HOSTED),
    )
