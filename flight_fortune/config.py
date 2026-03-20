"""Load API key from environment."""
import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_env_path)


def get_api_key() -> str | None:
    """Return IGNAV_API_KEY from environment, or None if not set."""
    return os.getenv("IGNAV_API_KEY")


def get_agency_name() -> str:
    """Return agency/company name for B2B branding."""
    return os.getenv("AGENCY_NAME", "Travel Agency")


def get_markup_percent() -> float:
    """Return markup percentage for agent pricing (0-100)."""
    try:
        return float(os.getenv("MARKUP_PERCENT", "0"))
    except ValueError:
        return 0.0
