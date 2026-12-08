"""기획 검증 — 외부 API · LLM 호출 확인 (1일차 16시까지)

docs/01_기획_도메인_시나리오_Tool.md 의 '⚠️ 확인' 항목을 실제 응답으로 확인한다.

실행 (프로젝트 루트에서):
    python scripts/check_apis.py --riot-id "이름#태그"
    python scripts/check_apis.py --riot-id "이름#태그" --partner "친구#태그"
    python scripts/check_apis.py --riot-id "이름#태그" --skip-llm

    --partner 를 주면 더블업에서 친구와 함께한 판을 찾는다.

확인 항목:
    1. ACCOUNT-V1      Riot ID → puuid
    2. TFT-MATCH-V1    매치 ID 목록, 매치 상세 필드, 게임 모드 분포, 더블업 필드
    3. TFT-LEAGUE-V1   솔로 · 더블업 랭크 (by-puuid 경로, 안 되면 summoner 경유)
    4. Data Dragon     시너지 · 유닛 ID → 한글 이름 변환율
    5. YouTube         영상 검색 1건
    6. LLM             1회 호출 + Tool 명세를 줬을 때 Tool 호출을 고르는지

받은 실제 응답은 scripts/samples/ 에 저장한다 (개인 정보 포함 — 커밋 제외).
키는 출력하지 않는다. 오류 원문 대신 HTTP 상태 코드만 보여 준다.
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
load_dotenv()

REGION = "https://asia.api.riotgames.com"     # ACCOUNT · MATCH — 지역 라우팅
PLATFORM = "https://kr.api.riotgames.com"     # LEAGUE · SUMMONER — 서버 라우팅
DDRAGON = "https://ddragon.leagueoflegends.com"
SAMPLES = Path(__file__).parent / "samples"

# 알려진 TFT queue_id — 응답으로 확인하는 값이다
QUEUE_NAMES = {1090: "일반", 1100: "랭크", 1130: "초고속", 1160: "더블업"}
MAX_DETAILS = 10            # 매치 상세는 최대 10건만 (2분 100회 한도)

results: list[tuple[str, bool, str]] = []


def report(name: str, passed: bool, detail: str = ""):
    results.append((name, passed, detail))
    mark = "PASS" if passed else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))


def save(name: str, data):
    SAMPLES.mkdir(exist_ok=True)
    (SAMPLES / f"{name}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get(url: str, *, headers=None, params=None):
    """(상태 코드, JSON 또는 None). 예외 원문에는 키가 섞일 수 있어 내보내지 않는다."""
    try:
        res = requests.get(url, headers=headers, params=params, timeout=10)
    except requests.RequestException:
        return None, None
    try:
        body = res.json()
    except ValueError:
        body = None
    if res.status_code == 429:
        print(f"    ! 호출 한도 초과 — Retry-After: {res.headers.get('Retry-After', '?')}초")
    return res.status_code, body


def status_hint(code):
    return {None: "네트워크 오류", 401: "키를 인식하지 못함 (틀림·만료·재발급 전 키)", 403: "키 만료 또는 권한 없음",
            404: "대상 없음", 429: "호출 한도 초과"}.get(code, f"HTTP {code}")


# ── 1. ACCOUNT-V1 ─────────────────────────────────────────────
def check_account(riot: dict, riot_id: str):
    name, _, tag = riot_id.partition("#")
    if not name or not tag:
        report("Riot ID 형식", False, "'이름#태그' 형식이어야 합니다")
        return None
    code, body = get(f"{REGION}/riot/account/v1/accounts/by-riot-id/"
                     f"{quote(name)}/{quote(tag)}", headers=riot)
    ok = code == 200 and body and "puuid" in body
    report(f"ACCOUNT-V1 ({riot_id})", ok,
           "puuid 받음" if ok else status_hint(code))
    return body["puuid"] if ok else None


# ── 2. TFT-MATCH-V1 ───────────────────────────────────────────
def check_matches(riot: dict, puuid: str, partner_puuid: str | None):
    code, ids = get(f"{REGION}/tft/match/v1/matches/by-puuid/{puuid}/ids",
                    headers=riot, params={"count": 20})
    ok = code == 200 and isinstance(ids, list)
    report("TFT-MATCH 매치 ID 목록", ok,
           f"{len(ids)}건" if ok else status_hint(code))
    if not ok or not ids:
        return

    details = []
    for mid in ids[:MAX_DETAILS]:
        code, body = get(f"{REGION}/tft/match/v1/matches/{mid}", headers=riot)
        if code == 200 and body:
            details.append(body)
        elif code in (401, 403, 429):
            break
    report("TFT-MATCH 매치 상세", bool(details),
           f"{len(details)}/{min(len(ids), MAX_DETAILS)}건")
    if not details:
        return
    save("match_detail_first", details[0])

    # 게임 모드 분포
    queues = Counter(d["info"].get("queue_id") for d in details)
    dist = ", ".join(f"{QUEUE_NAMES.get(q, '알 수 없음')}({q}) {n}판"
                     for q, n in queues.items())
    print(f"    · 게임 모드 분포: {dist}")

    # 필드 존재 확인 (내 participant 기준)
    info = details[0]["info"]
    me = next((p for p in info.get("participants", [])
               if p.get("puuid") == puuid), {})
    for field, where in [("queue_id", info), ("tft_set_number", info),
                         ("game_length", info), ("game_datetime", info),
                         ("placement", me), ("time_eliminated", me),
                         ("traits", me), ("units", me)]:
        report(f"필드 {field}", field in where,
               repr(where.get(field))[:60] if field in where else "없음")
    if me.get("traits"):
        print(f"    · traits[0] 키: {sorted(me['traits'][0].keys())}")

    # 더블업
    duo = [d for d in details if d["info"].get("queue_id") == 1160]
    if not duo:
        print("    · 최근 상세 조회 범위에 더블업(1160) 판이 없어 더블업 필드는 확인하지 못했습니다")
        return
    save("match_detail_double_up", duo[0])
    parts = duo[0]["info"]["participants"]
    report("더블업 partner_group_id", all("partner_group_id" in p for p in parts),
           "있음" if all("partner_group_id" in p for p in parts) else "없음")
    places = sorted({p.get("placement") for p in parts})
    print(f"    · 더블업 placement 값 범위: {places}  (1~4 이면 팀 순위, 1~8 이면 개인 순위)")
    if partner_puuid:
        together = [d for d in duo
                    if partner_puuid in d["metadata"].get("participants", [])]
        same_team = 0
        for d in together:
            ps = {p["puuid"]: p.get("partner_group_id") for p in d["info"]["participants"]}
            if ps.get(puuid) is not None and ps.get(puuid) == ps.get(partner_puuid):
                same_team += 1
        report("친구와 같은 팀으로 한 더블업", same_team > 0,
               f"{same_team}판 / 친구가 있었던 판 {len(together)}판")


# ── 3. TFT-LEAGUE-V1 ──────────────────────────────────────────
def check_league(riot: dict, puuid: str):
    code, entries = get(f"{PLATFORM}/tft/league/v1/by-puuid/{puuid}", headers=riot)
    route = "by-puuid"
    if code != 200:
        print(f"    · by-puuid 경로 실패({status_hint(code)}) — summoner 경유로 다시 시도")
        code, summ = get(f"{PLATFORM}/tft/summoner/v1/summoners/by-puuid/{puuid}",
                         headers=riot)
        if code == 200 and summ and "id" in summ:
            code, entries = get(f"{PLATFORM}/tft/league/v1/entries/by-summoner/"
                                f"{summ['id']}", headers=riot)
            route = "summoner 경유"
    ok = code == 200 and isinstance(entries, list)
    report("TFT-LEAGUE 랭크", ok, f"{route}, {len(entries)}개 큐" if ok
           else status_hint(code))
    if not ok:
        return
    save("league_entries", entries)
    for e in entries:
        print(f"    · {e.get('queueType')}: {e.get('tier')} {e.get('rank', '')} "
              f"{e.get('leaguePoints')} LP")
    queues = {e.get("queueType") for e in entries}
    report("솔로 랭크 RANKED_TFT", "RANKED_TFT" in queues,
           "" if "RANKED_TFT" in queues else "배치 전이거나 항목 없음")
    report("더블업 랭크 RANKED_TFT_DOUBLE_UP", "RANKED_TFT_DOUBLE_UP" in queues,
           "" if "RANKED_TFT_DOUBLE_UP" in queues else "배치 전이거나 항목 없음")


# ── 4. Data Dragon ────────────────────────────────────────────
def check_ddragon():
    code, versions = get(f"{DDRAGON}/api/versions.json")
    if code != 200 or not versions:
        report("Data Dragon 버전", False, status_hint(code))
        return
    ver = versions[0]
    report("Data Dragon 버전", True, ver)

    first = SAMPLES / "match_detail_first.json"
    match = json.loads(first.read_text(encoding="utf-8")) if first.exists() else None
    for kind, field, key in [("tft-trait", "traits", "name"),
                             ("tft-champion", "units", "character_id")]:
        code, body = get(f"{DDRAGON}/cdn/{ver}/data/ko_KR/{kind}.json")
        if code != 200 or not body or "data" not in body:
            report(f"Data Dragon {kind}.json", False, status_hint(code))
            continue
        data = body["data"]
        # 키가 내부 ID 인지, 값의 id 필드가 내부 ID 인지 둘 다 본다
        names = {}
        for k, v in data.items():
            names[k] = v.get("name")
            if isinstance(v, dict) and v.get("id"):
                names[v["id"]] = v.get("name")
        sample_key = next(iter(data))
        print(f"    · {kind} 키 예: {sample_key!r} → {data[sample_key].get('name')!r}")
        if not match:
            report(f"Data Dragon {kind}.json", True, f"{len(data)}개 (매치 없음, 변환율 생략)")
            continue
        ids = {x.get(key) for p in match["info"]["participants"]
               for x in p.get(field, [])}
        hit = [i for i in ids if i in names]
        miss = sorted(i for i in ids if i not in names)
        report(f"{kind} 한글 이름 변환", len(hit) == len(ids),
               f"{len(hit)}/{len(ids)}개 변환" + (f", 못 찾음 예: {miss[:3]}" if miss else ""))


# ── 5. YouTube ────────────────────────────────────────────────
def check_youtube():
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        report("YouTube 검색", False, "YOUTUBE_API_KEY 없음")
        return
    after = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    code, body = get("https://www.googleapis.com/youtube/v3/search", params={
        "part": "snippet", "q": "롤체 덱 공략", "type": "video", "maxResults": 1,
        "regionCode": "KR", "relevanceLanguage": "ko", "publishedAfter": after,
        "key": key})
    items = (body or {}).get("items", [])
    ok = code == 200 and bool(items)
    report("YouTube 검색", ok,
           items[0]["snippet"]["title"][:50] if ok else status_hint(code))


# ── 6. LLM ────────────────────────────────────────────────────
def check_llm():
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        report("LLM 호출", False, "OPENAI_API_KEY 없음")
        return
    base = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL") or "gpt-5.4"
    tool = {"type": "function", "function": {
        "name": "get_recent_matches",
        "description": "사용자나 친구의 최근 TFT 전적을 근거로 계획하거나 질문에 답해야 할 때 가장 먼저 부른다.",
        "parameters": {"type": "object",
                       "properties": {"riot_id": {"type": "string", "description": "이름#태그"}},
                       "required": ["riot_id"]}}}
    try:
        res = requests.post(f"{base}/chat/completions", timeout=30,
                            headers={"Authorization": f"Bearer {key}"},
                            json={"model": model, "tools": [tool], "messages": [
                                {"role": "user",
                                 "content": "내 Riot ID는 테스트#KR1 이야. 최근 전적으로 잘 되는 덱 알려줘"}]})
    except requests.RequestException:
        report("LLM 호출", False, "네트워크 오류")
        return
    if res.status_code != 200:
        report("LLM 호출", False, f"{status_hint(res.status_code)} (모델: {model})")
        return
    report("LLM 호출", True, f"모델 {model}")
    calls = res.json()["choices"][0]["message"].get("tool_calls") or []
    picked = [c["function"]["name"] for c in calls]
    report("LLM 이 Tool 호출을 선택", "get_recent_matches" in picked,
           f"{picked} {calls[0]['function']['arguments'] if calls else ''}")


def main():
    ap = argparse.ArgumentParser(description="외부 API · LLM 호출 확인")
    ap.add_argument("--riot-id", required=True, help='내 Riot ID, 예: "이름#KR1"')
    ap.add_argument("--partner", help="더블업 친구 Riot ID (선택)")
    ap.add_argument("--skip-llm", action="store_true")
    args = ap.parse_args()

    riot_key = os.getenv("RIOT_API_KEY")
    riot = {"X-Riot-Token": riot_key or ""}

    print("\n1. ACCOUNT-V1")
    if not riot_key:
        report("RIOT_API_KEY", False, ".env 에 없음 — Riot 항목을 건너뜁니다")
        puuid = partner_puuid = None
    else:
        puuid = check_account(riot, args.riot_id)
        partner_puuid = check_account(riot, args.partner) if args.partner else None

    if puuid:
        print("\n2. TFT-MATCH-V1")
        check_matches(riot, puuid, partner_puuid)
        print("\n3. TFT-LEAGUE-V1")
        check_league(riot, puuid)

    print("\n4. Data Dragon")
    check_ddragon()
    print("\n5. YouTube Data API")
    check_youtube()
    if not args.skip_llm:
        print("\n6. LLM")
        check_llm()

    failed = [r for r in results if not r[1]]
    print(f"\n결과: {len(results) - len(failed)}/{len(results)} PASS")
    for name, _, detail in failed:
        print(f"  - FAIL {name}: {detail}")
    if SAMPLES.exists():
        print(f"실제 응답 저장 위치: {SAMPLES}  (커밋 제외)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
