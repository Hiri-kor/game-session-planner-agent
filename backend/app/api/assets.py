"""화면 장식용 이미지 주소 — Riot Data Dragon (비상업 팬 프로젝트, 화면 하단에 Riot 고지문 표시)"""
from fastapi import APIRouter, HTTPException

from ..tools import ddragon

router = APIRouter(prefix="/api/assets", tags=["assets"])


@router.get("")
def get_assets():
    """현재 세트의 챔피언 스플래시 · 시너지 아이콘(한글 이름 → 주소), 랭크 엠블럼(티어 → 주소), 모드 아이콘, 전장 아트"""
    try:
        return ddragon.assets()
    except Exception:
        raise HTTPException(status_code=503, detail="이미지 목록을 불러오지 못했습니다.")
