"""Data Dragon — TFT 시너지 · 유닛 내부 ID → 한글 이름, 그리고 화면에 쓸 이미지 주소

get_match_detail 내부에서만 이름 변환에 쓴다. 이름 변환에는 모델 판단이 필요 없으므로 Tool 로 두지 않는다.
Data Dragon 을 못 불러와도 상세 조회는 실패시키지 않는다 — 이름만 None 으로 둔다.
"""
import re

import requests

from .config import DDRAGON, TIMEOUT

_names: dict[str, str] | None = None     # 프로세스가 살아 있는 동안 한 번만 불러온다
_assets: dict | None = None


def _version() -> str:
    return requests.get(f"{DDRAGON}/api/versions.json", timeout=TIMEOUT).json()[0]


def _data(ver: str, kind: str) -> dict:
    return requests.get(f"{DDRAGON}/cdn/{ver}/data/ko_KR/{kind}.json", timeout=TIMEOUT).json()["data"]


def _load() -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        ver = _version()
        for kind in ("tft-trait", "tft-champion"):
            for key, item in _data(ver, kind).items():
                # 키가 내부 ID 인 파일(trait)과 파일 경로인 파일(champion)이 섞여 있다
                if item.get("name"):
                    names[key] = item["name"]
                    if item.get("id"):
                        names[item["id"]] = item["name"]
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return {}
    return names


def name_ko(internal_id: str) -> str | None:
    global _names
    if _names is None or not _names:
        _names = _load()                  # 실패했으면 다음 호출에서 다시 시도한다
    return _names.get(internal_id)


def assets() -> dict:
    """화면 장식용 이미지 주소 — 현재 세트 챔피언(스플래시) · 시너지 아이콘 · 랭크 엠블럼 · 모드 아이콘 · 전장 아트.
    같은 이름이 여러 세트에 있으면 현재 세트를 쓴다."""
    global _assets
    if _assets:
        return _assets
    ver = _version()
    img = f"{DDRAGON}/cdn/{ver}/img"
    champs, traits = _data(ver, "tft-champion"), _data(ver, "tft-trait")
    sets = [int(m) for x in list(champs.values()) + list(traits.values())
            for m in re.findall(r"TFT_Set(\d+)", x.get("image", {}).get("full", ""))]
    cur = max(sets) if sets else None
    tag = f"TFT_Set{cur}" if cur else ""

    def pick(data: dict, folder: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for x in data.values():
            name, full = x.get("name"), x.get("image", {}).get("full")
            if not name or not full:
                continue
            if tag in full or name not in out:          # 현재 세트가 우선
                out[name] = f"{img}/{folder}/{full}"
        return out

    cur_champs = {k: v for k, v in champs.items() if tag in v.get("image", {}).get("full", "")} or champs
    costs = {v["name"]: v.get("cost") for v in cur_champs.values() if v.get("name")}
    regalia = _data(ver, "tft-regalia")
    arenas = _data(ver, "tft-arena")
    queues = _data(ver, "tft-queues")
    _assets = {
        "version": ver, "set": cur,
        "champions": pick(cur_champs, "tft-champion"),
        "costs": costs,                                   # 상점 테두리 색 (1~5코)
        "traits": pick({k: v for k, v in traits.items() if tag in v.get("image", {}).get("full", "")} or traits,
                       "tft-trait"),
        "regalia": {tier.upper(): f"{img}/tft-regalia/{v['image']['full']}"
                    for tier, v in regalia.get("RANKED_TFT", {}).items()},
        "queues": {q["id"]: f"{img}/tft-queue/{q['image']['full']}" for q in queues.values() if q.get("image")},
        "arenas": [f"{img}/tft-arena/{a['image']['full']}" for a in list(arenas.values())[-12:]],
    }
    return _assets
