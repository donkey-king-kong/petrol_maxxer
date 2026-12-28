"""Settings from the environment and .env."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER_KEY = "your-deepseek-api-key-here"


@dataclass(frozen=True)
class Config:
    api_key: str | None
    base_url: str
    model: str


def load_config() -> Config:
    load_dotenv(ROOT / ".env")
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    return Config(
        api_key=key if key and key != PLACEHOLDER_KEY else None,
        base_url=os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com",
        model=os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
    )
