"""Riot 외부 API 툴 — 후보 조회(F3002) · 상세정보 조회(F3003) · 랭크 조회"""
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import base, cache, ddragon
from .client import get_json
from .config import RIOT_PLATFORM, RIOT_REGION, riot_key

KST = timezone(timedelta(hours=9))
DEFAULT_COUNT = 20
MAX_COUNT = 60
RANK_QUEUES = {"solo": "RANKED_TFT", "duo": "RANKED_TFT_DOUBLE_UP"}
TAG_PARTICLES = ("이에요", "입니다", "예요", "이야", "이요", "이고", "인데", "야", "요", "임")


def _headers():
    key = riot_key()
    if not key:
        return None, base.fail(base.INVALID_KEY, "Riot API 키가 설정되지 않았습니다. .env 의 RIOT_API_KEY 를 확인해 주세요.")
    return {"X-Riot-Token": key}, None


def _parse_riot_id(riot_id) -> tuple[str, str] | None:
    if not isinstance(riot_id, str):
        return None
    name, sep, tag = riot_id.strip().partition("#")
    if not sep or not name.strip() or not tag.strip():
        return None
    return name.strip(), tag.strip()


# ── ① 후보 조회 ───────────────────────────────────────────────
def get_recent_matches(riot_id: str, count: int = DEFAULT_COUNT) -> dict:
    parsed = _parse_riot_id(riot_id)
    if not parsed:
        return base.fail(base.BAD_ARGUMENT, "Riot ID는 '이름#태그' 형식이어야 합니다.")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
        return base.fail(base.BAD_ARGUMENT, f"count는 1~{MAX_COUNT} 사이의 정수여야 합니다.")
    headers, err = _headers()
    if err:
        return err

    name, tag = parsed
    account, err = get_json(f"{RIOT_REGION}/riot/account/v1/accounts/by-riot-id/"
                            f"{quote(name)}/{quote(tag)}", headers=headers, service="Riot")
    corrected = None
    if err and err["error"]["code"] == base.NOT_FOUND:
        # "이름#태그야"처럼 문장 끝 조사가 붙어 들어온 경우 — 조사를 뗀 태그로 한 번만 다시 찾는다
        for p in TAG_PARTICLES:
            if tag.endswith(p) and len(tag) - len(p) >= 2:
                account, err2 = get_json(f"{RIOT_REGION}/riot/account/v1/accounts/by-riot-id/"
                                         f"{quote(name)}/{quote(tag[:-len(p)])}", headers=headers, service="Riot")
                if not err2:
                    err, corrected = None, f"{name}#{tag[:-len(p)]}"
                break
    if err:
        if err["error"]["code"] == base.NOT_FOUND:
            return base.fail(base.NOT_FOUND, f"Riot ID '{riot_id}'를 찾지 못했습니다.")
        return err

    puuid = account["puuid"]
    ids, err = get_json(f"{RIOT_REGION}/tft/match/v1/matches/by-puuid/{puuid}/ids",
                        headers=headers, params={"count": count}, service="Riot")
    if err:
        return err
    if not ids:
        return base.fail(base.NO_DATA, f"'{riot_id}'의 최근 TFT 매치가 없습니다.")

    note = None
    if len(ids) < count:     # 요청한 범위와 실제 범위가 다르면 밝힌다 (F3002)
        note = f"요청한 {count}판 중 최근 매치가 {len(ids)}판뿐입니다."
    if corrected:
        note = (note + " " if note else "") + f"Riot ID를 '{corrected}'(으)로 고쳐 찾았습니다."
    return base.ok({
        "puuid": puuid,
        "riot_id": f"{account.get('gameName', name)}#{account.get('tagLine', tag)}",
        "match_ids": ids,
        "requested": count,
        "returned": len(ids),
        "note": note,
    })


# ── ② 상세정보 조회 ───────────────────────────────────────────
def _player(p: dict) -> dict:
    """판단에 쓸 값만 뽑는다. 비어 있는 값은 채우지 않고 None 으로 둔다."""
    t = p.get("time_eliminated")
    return {
        "puuid": p["puuid"],
        "placement": p.get("placement"),
        "time_eliminated_sec": round(t, 1) if isinstance(t, (int, float)) else None,
        "partner_group_id": p.get("partner_group_id"),   # 없으면 None → 더블업 대체 순서 ① 건너뜀
        "traits": [                                      # 활성화된 시너지만
            {"id": tr.get("name"), "name_ko": ddragon.name_ko(tr.get("name", "")),
             "style": tr.get("style"), "tier_current": tr.get("tier_current"),
             "num_units": tr.get("num_units")}
            for tr in p.get("traits", []) if (tr.get("tier_current") or 0) > 0
        ],
        "units": [                                       # 응답의 name 은 비어 있어 character_id 로 식별
            {"id": u.get("character_id"), "name_ko": ddragon.name_ko(u.get("character_id", "")),
             "star": u.get("tier"), "item_count": len(u.get("itemNames") or [])}  # 핵심 유닛 판별용
            for u in p.get("units", [])
        ],
    }


def get_match_detail(match_id: str, puuids: list) -> dict:
    if not isinstance(match_id, str) or not match_id.strip():
        return base.fail(base.BAD_ARGUMENT, "match_id가 비어 있습니다.")
    if (not isinstance(puuids, list) or not 1 <= len(puuids) <= 2
            or not all(isinstance(x, str) and x for x in puuids)):
        return base.fail(base.BAD_ARGUMENT, "puuids는 플레이어 식별자 1~2개의 목록이어야 합니다.")

    match = cache.get_match(match_id)
    cached = match is not None
    if not cached:
        headers, err = _headers()
        if err:
            return err
        match, err = get_json(f"{RIOT_REGION}/tft/match/v1/matches/{match_id}",
                              headers=headers, service="Riot")
        if err:
            if err["error"]["code"] == base.NOT_FOUND:
                return base.fail(base.NOT_FOUND, f"매치 '{match_id}'를 찾지 못했습니다.")
            return err
        cache.put_match(match_id, match)

    info = match.get("info", {})
    by_puuid = {p.get("puuid"): p for p in info.get("participants", [])}
    if puuids[0] not in by_puuid:
        return base.fail(base.NOT_FOUND, "이 매치에 해당 플레이어가 없습니다.")
    if len(puuids) == 2 and puuids[1] not in by_puuid:
        return base.fail(base.NOT_TOGETHER, "이 매치에 함께하기로 한 친구가 없습니다.")

    played = info.get("game_datetime")
    return base.ok({
        "match_id": match_id,
        "queue_id": info.get("queue_id"),
        "game_type": info.get("tft_game_type"),
        "set_number": info.get("tft_set_number"),
        "played_at": (datetime.fromtimestamp(played / 1000, KST).isoformat(timespec="minutes")
                      if isinstance(played, (int, float)) else None),
        "players": [_player(by_puuid[x]) for x in puuids],
        "cached": cached,
    })


# ── ③ 랭크 조회 ───────────────────────────────────────────────
def get_rank(puuid: str, mode: str = "solo") -> dict:
    if not isinstance(puuid, str) or not puuid:
        return base.fail(base.BAD_ARGUMENT, "puuid가 비어 있습니다.")
    if mode not in RANK_QUEUES:
        return base.fail(base.BAD_ARGUMENT, "mode는 'solo' 또는 'duo'여야 합니다.")
    headers, err = _headers()
    if err:
        return err

    entries, err = get_json(f"{RIOT_PLATFORM}/tft/league/v1/by-puuid/{puuid}",
                            headers=headers, service="Riot")
    if err:
        return err
    queue = RANK_QUEUES[mode]
    entry = next((e for e in entries or [] if e.get("queueType") == queue), None)
    if not entry:
        label = "솔로" if mode == "solo" else "더블업"
        return base.fail(base.NO_RANK, f"{label} 랭크 기록이 없습니다 (배치 전).")
    return base.ok({
        "queue": queue,
        "tier": entry.get("tier"),
        "division": entry.get("rank"),
        "lp": entry.get("leaguePoints"),
        "wins": entry.get("wins"),
        "losses": entry.get("losses"),
    })
