"""Settings from environment variables. The .env file in the project root fills in missing values."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass
class Config:
    telegram_token: str = ""
    telegram_chat_id: str = ""
    serpapi_key: str = ""
    data_dir: Path = ROOT / "data"
    adults: int = 2
    origins: list[str] = field(default_factory=lambda: ["MUC", "FMM"])
    nonstop: bool = True
    search_minutes: float = 8      # time for all flight searches (your own IP: requests are spread over it)
    min_pause: float = 1.0         # minimum seconds between two Google requests from your own IP
    request_delay: float = 2.5     # maximum pause; with proxies: seconds between requests from one IP
    travelpayouts_token: str = ""  # free token from travelpayouts.com (cached prices, all airlines)
    proxies: str = ""              # comma-separated proxies for the Google requests
    proxy_file: str = ""           # file with one proxy per line
    proxy_list_url: str = ""       # proxy provider download link (one proxy per line)
    proxy_direct: bool = True      # also use your own connection in the rotation
    free_proxies: bool = False     # find and test free public proxies (src/free_proxies.py)
    proxy_rest_minutes: float = 30 # pause for a blocked proxy (use 0 for a rotating gateway)
    horizon_days: int = 180        # search trips that start within this many days (Google: max tested 180)
    lead_days: int = 45            # earliest departure: this many days from today
    shortlist: int = 50            # options the AI evaluates
    max_per_city: int = 3
    max_picks: int = 6
    hotel_lookups: int = 7         # cities with a hotel search (Booking.com; SerpApi fallback: 7 x 31 < 250/month)
    min_hotel_score: float = 8.0   # review score out of 10 (Google Hotels: half of it, out of 5)
    min_hotel_reviews: int = 30
    publish_report: bool = True    # deploy site/ to Wasmer Edge after each run
    claude_bin: str = "claude"
    claude_model: str = ""         # empty: the default model of your Claude Code login
    claude_effort: str = "medium"

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        return cls(
            telegram_token=_env("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=_env("TELEGRAM_CHAT_ID", ""),
            serpapi_key=_env("SERPAPI_KEY", ""),
            data_dir=Path(_env("DATA_DIR", str(ROOT / "data"))),
            adults=int(_env("ADULTS", "2")),
            origins=_env("ORIGINS", "MUC,FMM").split(","),
            nonstop=_env("NONSTOP", "1") == "1",
            search_minutes=float(_env("SEARCH_MINUTES", "8")),
            min_pause=float(_env("MIN_PAUSE", "1.0")),
            request_delay=float(_env("REQUEST_DELAY", "2.5")),
            travelpayouts_token=_env("TRAVELPAYOUTS_TOKEN", ""),
            proxies=_env("PROXIES", ""),
            proxy_file=_env("PROXY_FILE", ""),
            proxy_list_url=_env("PROXY_LIST_URL", ""),
            proxy_direct=_env("PROXY_DIRECT", "1") == "1",
            free_proxies=_env("FREE_PROXIES", "0") == "1",
            proxy_rest_minutes=float(_env("PROXY_REST_MINUTES", "30")),
            horizon_days=int(_env("HORIZON_DAYS", "180")),
            lead_days=int(_env("LEAD_DAYS", "45")),
            shortlist=int(_env("SHORTLIST", "50")),
            max_picks=int(_env("MAX_PICKS", "6")),
            hotel_lookups=int(_env("HOTEL_LOOKUPS", "7")),
            min_hotel_score=float(_env("MIN_HOTEL_SCORE", "8.0")),
            publish_report=_env("PUBLISH_REPORT", "1") == "1",
            claude_bin=_env("CLAUDE_BIN", "claude"),
            claude_model=_env("CLAUDE_MODEL", ""),
            claude_effort=_env("CLAUDE_EFFORT", "medium"),
        )
