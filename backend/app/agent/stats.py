"""제약 적합성 판단에 쓰는 계산 (F3008) — 모두 규칙과 산술이며 LLM을 쓰지 않는다.

입력 details: { match_id: { queue_id, set_number, players: { puuid: player } } }
player: get_match_detail 의 players[i] (placement, time_eliminated_sec, partner_group_id, traits, units)
"""
import math
from collections import Counter, defaultdict

from .. import settings

TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER"]
APEX = {"MASTER", "GRANDMASTER", "CHALLENGER"}
DIVISIONS = {"IV": 0, "III": 1, "II": 2, "I": 3}
TIER_KO = {"IRON": "아이언", "BRONZE": "브론즈", "SILVER": "실버", "GOLD": "골드", "PLATINUM": "플래티넘",
           "EMERALD": "에메랄드", "DIAMOND": "다이아몬드", "MASTER": "마스터",
           "GRANDMASTER": "그랜드마스터", "CHALLENGER": "챌린저"}


# ── 덱 정의 ───────────────────────────────────────────────────
def _label(item: dict) -> str:
    return item.get("name_ko") or item.get("id") or "?"


def deck_of(player: dict) -> dict:
    """덱 = 활성 시너지 중 단계(style)와 유닛 수가 높은 상위 2개. 핵심 유닛 = 아이템이 가장 많은 유닛."""
    traits = sorted(player.get("traits") or [],
                    key=lambda t: (-(t.get("style") or 0), -(t.get("num_units") or 0), t.get("id") or ""))
    top = [_label(t) for t in traits[:2]]
    units = player.get("units") or []
    carry = max(units, key=lambda u: (u.get("item_count") or 0, u.get("star") or 0), default=None)
    return {"key": " + ".join(top) if top else "시너지 없음",
            "traits": top,
            "carry": carry.get("name_ko") if carry and (carry.get("item_count") or 0) > 0 else None}


# ── 판 목록 만들기 ────────────────────────────────────────────
def current_set(details: dict) -> int | None:
    """조회한 판 중 가장 최근 세트 번호. 이전 세트 판은 지금의 계획에 근거가 되지 못한다."""
    sets = [d.get("set_number") for d in details.values() if d.get("set_number")]
    return max(sets) if sets else None


def games_of(details: dict, puuid: str, queues: set[int]) -> tuple[list[dict], Counter]:
    """해당 플레이어의 판 중 현재 세트 · queues 에 드는 것만. 나머지는 제외 사유별로 센다."""
    games, excluded = [], Counter()
    cur = current_set(details)
    for mid, d in details.items():
        p = (d.get("players") or {}).get(puuid)
        if not p:
            continue
        q = d.get("queue_id")
        if cur and d.get("set_number") != cur:
            excluded[f"이전 세트({d.get('set_number')})"] += 1
            continue
        if q not in queues:
            excluded[settings.QUEUE_NAMES.get(q, f"기타 모드({q})")] += 1
            continue
        if p.get("placement") is None:
            excluded["순위 정보 없음"] += 1
            continue
        deck = deck_of(p)
        games.append({"match_id": mid, "queue_id": q, "placement": p["placement"],
                      "minutes": (p["time_eliminated_sec"] / 60) if p.get("time_eliminated_sec") else None,
                      "partner_group_id": p.get("partner_group_id"),
                      "deck": deck["key"], "traits": deck["traits"], "carry": deck["carry"]})
    return games, excluded


def together_games(details: dict, me: str, partner: str) -> list[dict]:
    """두 사람이 같은 팀으로 한 더블업 판. partner_group_id 가 없으면(None) 같은 팀으로 보지 않는다."""
    out = []
    cur = current_set(details)
    for mid, d in details.items():
        ps = d.get("players") or {}
        a, b = ps.get(me), ps.get(partner)
        if (d.get("queue_id") in settings.DUO_QUEUES and a and b
                and (not cur or d.get("set_number") == cur)
                and a.get("partner_group_id") is not None
                and a.get("partner_group_id") == b.get("partner_group_id")
                and a.get("placement") is not None):
            da, db = deck_of(a), deck_of(b)
            out.append({"match_id": mid, "placement": a["placement"],
                        "minutes": (a["time_eliminated_sec"] / 60) if a.get("time_eliminated_sec") else None,
                        "deck": f"{da['key']} / {db['key']}", "traits": da["traits"],
                        "carry": da["carry"], "partner_carry": db["carry"]})
    return out


# ── 덱 통계와 판정 ────────────────────────────────────────────
def deck_stats(games: list[dict], max_avg: float, min_samples: int,
               preferred: str | None = None) -> tuple[list[dict], list[dict]]:
    """(추천, 제외). 추천은 표본 충분 + 평균 순위 기준 이하. 제외에는 사유를 단다."""
    groups = defaultdict(list)
    for g in games:
        groups[g["deck"]].append(g)
    passed, failed = [], []
    for deck, gs in groups.items():
        places = [g["placement"] for g in gs]
        avg = round(sum(places) / len(places), 2)
        carries = Counter(g["carry"] for g in gs if g.get("carry"))
        row = {"deck": deck, "games": len(gs), "avg_placement": avg,
               "top4_rate_pct": round(sum(p <= 4 for p in places) / len(places) * 100),
               "traits": gs[0]["traits"], "carry": carries.most_common(1)[0][0] if carries else None}
        if gs[0].get("partner_carry"):
            row["partner_carry"] = gs[0]["partner_carry"]
        carries_all = set(carries)
        if preferred and not any(preferred in t for t in row["traits"]) and preferred not in deck \
                and preferred not in carries_all:          # 챔피언 이름을 말하면 핵심 유닛과 비교한다
            failed.append({**row, "reason": f"선호 '{preferred}'가 들어간 덱이 아님"})
        elif len(gs) < min_samples:
            failed.append({**row, "reason": f"표본 부족 ({len(gs)}판 < {min_samples}판)"})
        elif avg > max_avg:
            failed.append({**row, "reason": f"평균 순위 {avg}등 > 기준 {max_avg}등"})
        else:
            passed.append(row)
    passed.sort(key=lambda r: (r["avg_placement"], -r["games"]))
    failed.sort(key=lambda r: (-r["games"], r["avg_placement"]))
    return passed, failed


# ── 최근 판 분석 (코칭 · 전적 질문용) ─────────────────────────
def profile(details: dict, puuid: str) -> dict:
    """최근 랭크 · 일반 판의 성적 요약 — LLM 코칭의 근거. 모두 계산 값이다."""
    games, excluded = games_of(details, puuid, settings.SOLO_QUEUES)
    if not games:
        return {"games_used": 0, "excluded_modes": dict(excluded)}
    places = [g["placement"] for g in games]                 # 최근 판이 앞
    n = len(places)
    dist = Counter(places)
    by_queue = defaultdict(list)
    for g in games:
        by_queue[settings.QUEUE_NAMES.get(g["queue_id"], str(g["queue_id"]))].append(g["placement"])
    decks, _ = deck_stats(games, 8.0, 1)
    decks.sort(key=lambda d: (-d["games"], d["avg_placement"]))
    mins = [g["minutes"] for g in games if g.get("minutes")]
    early = [g["minutes"] for g in games if g.get("minutes") and g["placement"] >= 7]
    half = n // 2
    out = {
        "games_used": n,
        "excluded_modes": dict(excluded),
        "avg_placement": round(sum(places) / n, 2),
        "top4_rate_pct": round(sum(p <= 4 for p in places) / n * 100),
        "first_rate_pct": round(dist[1] / n * 100),
        "bottom2_rate_pct": round(sum(p >= 7 for p in places) / n * 100),
        "placement_counts": {f"{k}등": dist.get(k, 0) for k in range(1, 9)},
        "by_mode": {k: {"games": len(v), "avg_placement": round(sum(v) / len(v), 2)} for k, v in by_queue.items()},
        "decks": [{k: d[k] for k in ("deck", "games", "avg_placement", "top4_rate_pct", "carry")} for d in decks[:6]],
        "distinct_decks": len(decks),
        "avg_play_min": round(sum(mins) / len(mins), 1) if mins else None,
        "avg_min_when_7th_8th": round(sum(early) / len(early), 1) if early else None,
    }
    if half >= 3:      # 최근 절반 vs 이전 절반 — 흐름
        recent, older = places[:half], places[half:]
        out["trend"] = {"recent_avg": round(sum(recent) / len(recent), 2), "older_avg": round(sum(older) / len(older), 2),
                        "recent_games": len(recent), "older_games": len(older)}
    return out


def humanize_profile(p: dict) -> dict:
    """LLM에 넘길 때 키를 사람이 읽는 이름으로 — 답변에 'distinct_decks' 같은 내부 이름이 섞이지 않게"""
    if not p or not p.get("games_used"):
        return {"분석한 판수": 0, "분석에서 뺀 판": p.get("excluded_modes") if p else None}
    out = {
        "분석한 판수 (랭크 + 일반, 최근 판부터)": p["games_used"],
        "분석에서 뺀 판": p.get("excluded_modes"),
        "평균 순위": f"{p['avg_placement']}등",
        "4등 안에 든 비율": f"{p['top4_rate_pct']}%",
        "1등 비율": f"{p['first_rate_pct']}%",
        "7~8등 비율": f"{p['bottom2_rate_pct']}%",
        "순위별 횟수": p["placement_counts"],
        "모드별 성적": {k: f"{v['games']}판, 평균 {v['avg_placement']}등" for k, v in p["by_mode"].items()},
        "자주 쓴 덱 (판수 순)": [f"{d['deck']}: {d['games']}판, 평균 {d['avg_placement']}등, 4등 안 {d['top4_rate_pct']}%"
                            + (f", 핵심 유닛 {d['carry']}" if d.get("carry") else "") for d in p["decks"]],
        "사용한 덱 종류 수": p["distinct_decks"],
        "평균 플레이 시간": f"{p['avg_play_min']}분" if p.get("avg_play_min") else None,
        "7~8등 판의 평균 플레이 시간": f"{p['avg_min_when_7th_8th']}분" if p.get("avg_min_when_7th_8th") else None,
    }
    if p.get("trend"):
        t = p["trend"]
        out["최근 흐름"] = (f"최근 {t['recent_games']}판 평균 {t['recent_avg']}등, "
                         f"그 이전 {t['older_games']}판 평균 {t['older_avg']}등")
    return {k: v for k, v in out.items() if v is not None}


# ── 시간 ──────────────────────────────────────────────────────
def to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def window(start: str, end: str) -> tuple[int, int]:
    s, e = to_minutes(start), to_minutes(end)
    return (s, e + 1440) if e <= s else (s, e)


def fmt(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def intersect(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int] | None:
    s, e = max(a[0], b[0]), min(a[1], b[1])
    return (s, e) if e > s else None


def free_blocks(win: tuple[int, int], busy: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """가능 시간에서 일정이 잡힌 구간을 뺀 나머지 구간들"""
    blocks = [win]
    for b in busy:
        nxt = []
        for s, e in blocks:
            if b[1] <= s or b[0] >= e:
                nxt.append((s, e))
                continue
            if b[0] > s:
                nxt.append((s, b[0]))
            if b[1] < e:
                nxt.append((b[1], e))
        blocks = nxt
    return [x for x in blocks if x[1] > x[0]]


def time_plan(games: list[dict], win: tuple[int, int], buffer_min: int = settings.BUFFER_MIN) -> dict:
    """가능 판수 = 가능 시간 ÷ (평균 플레이 시간 + 판 사이 여유 시간)"""
    mins = [g["minutes"] for g in games if g.get("minutes")]
    length = win[1] - win[0]
    if not mins:
        return {"window_min": length, "avg_play_min": None, "buffer_min": buffer_min,
                "per_game_min": None, "estimated_games": None,
                "note": "플레이 시간 기록이 없어 가능 판수를 계산하지 않았습니다."}
    avg = sum(mins) / len(mins)
    per = avg + buffer_min
    return {"window_min": length, "avg_play_min": round(avg, 1), "buffer_min": buffer_min,
            "per_game_min": round(per, 1), "estimated_games": math.floor(length / per),
            "sample_games": len(mins)}


# ── LP 역산 ───────────────────────────────────────────────────
def lp_value(tier: str, division: str | None, lp: int) -> int:
    if tier in APEX:
        return len(TIERS[:-1]) * 400 + lp           # 마스터 이상은 단계 없이 LP가 이어진다
    return TIERS.index(tier) * 400 + DIVISIONS.get(division or "IV", 0) * 100 + lp


def lp_plan(rank: dict, target_tier: str, target_division: str | None, games: int | None) -> dict:
    """판당 필요 LP = 목표까지 남은 LP ÷ 가능 판수. 순위별 LP 획득량은 API로 확인할 수 없어 계산하지 않는다."""
    cur = lp_value(rank["tier"], rank.get("division"), rank.get("lp") or 0)
    tgt_div = None if target_tier in APEX else (target_division or "IV")
    tgt = lp_value(target_tier, tgt_div, 0)
    remaining = tgt - cur
    target_label = f"{TIER_KO.get(target_tier, target_tier)}{' ' + tgt_div if tgt_div else ''}"
    current_label = (f"{TIER_KO.get(rank['tier'], rank['tier'])}"
                     f"{'' if rank['tier'] in APEX else ' ' + (rank.get('division') or '')} {rank.get('lp')} LP")
    out = {"current": current_label, "target": target_label, "remaining_lp": remaining,
           "current_tier": rank["tier"], "target_tier": target_tier}      # 화면의 랭크 엠블럼용
    if remaining <= 0:
        out["note"] = "이미 목표 티어 이상입니다."
    elif games:
        out["lp_per_game_needed"] = math.ceil(remaining / games)
    else:
        out["note"] = "가능 판수를 계산하지 못해 판당 필요 LP를 구하지 않았습니다."
    return out
