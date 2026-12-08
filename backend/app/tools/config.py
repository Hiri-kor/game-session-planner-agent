"""환경변수와 경로. 키는 .env 에서만 읽는다 (NF3001)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]          # 프로젝트 루트
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "backend" / "data"                 # 캐시 DB 위치 (커밋 제외)

RIOT_REGION = "https://asia.api.riotgames.com"      # ACCOUNT · MATCH — 지역 라우팅
RIOT_PLATFORM = "https://kr.api.riotgames.com"      # LEAGUE — 서버 라우팅
DDRAGON = "https://ddragon.leagueoflegends.com"
YOUTUBE_SEARCH = "https://www.googleapis.com/youtube/v3/search"

TIMEOUT = 10


def riot_key() -> str | None:
    return os.getenv("RIOT_API_KEY") or None         # 호출할 때마다 읽는다 (키 교체 반영)


def youtube_key() -> str | None:
    return os.getenv("YOUTUBE_API_KEY") or None
