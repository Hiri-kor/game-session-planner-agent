"""Tool 단독 시험 — 검증 4.1 (F3001 ~ F3004)

실행 (backend 폴더에서):
    python -m app.tools --riot-id "이름#태그"

확인하는 것:
    · 등록한 Tool 의 이름 · 설명 · 입력 규격 목록
    · Tool 마다 정상 호출과 실패 호출 — 예외가 밖으로 나오지 않고 실패 형식으로 돌아오는지
    · count 를 주지 않았을 때 기본값(20) 적용
    · 후보 Tool 의 식별자가 상세 Tool 로 이어지는지
    · 보조 정보 Tool 의 결과 없음 형식
"""
import argparse
import json
import os
import sys

from . import TOOLS, catalog, run_tool

sys.stdout.reconfigure(encoding="utf-8")


def show(label: str, result: dict, brief=None):
    if result["ok"]:
        data = brief(result["data"]) if brief else result["data"]
        print(f"  ok    {label:<28} → {json.dumps(data, ensure_ascii=False)[:150]}")
    else:
        e = result["error"]
        print(f"  fail  {label:<28} → {e['code']}: {e['message']}")


def without_env(name: str, fn):
    saved = os.environ.pop(name, None)
    try:
        return fn()
    finally:
        if saved is not None:
            os.environ[name] = saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot-id", required=True)
    args = ap.parse_args()

    print("[등록된 Tool]")
    for c in catalog():
        kind = TOOLS[c["name"]].kind
        print(f"  {c['name']} ({kind}) — 입력: {list(c['parameters']['properties'])}"
              f" 필수: {c['parameters']['required']}")

    print("\n[get_recent_matches] 후보 조회 F3002")
    r = run_tool("get_recent_matches", {"riot_id": args.riot_id})
    show("정상 (count 생략 → 기본값)", r,
         lambda d: {k: d[k] for k in ("riot_id", "requested", "returned", "note")})
    show("형식 틀림", run_tool("get_recent_matches", {"riot_id": "태그없음"}))
    show("범위 밖 count", run_tool("get_recent_matches", {"riot_id": args.riot_id, "count": 999}))
    show("없는 Riot ID", run_tool("get_recent_matches", {"riot_id": "존재하지않는계정zz#0000"}))
    show("키 없음", without_env("RIOT_API_KEY",
         lambda: run_tool("get_recent_matches", {"riot_id": args.riot_id})))
    show("모르는 인자", run_tool("get_recent_matches", {"riot_id": args.riot_id, "region": "kr"}))
    if not r["ok"]:
        print("\n후보 조회가 실패해 이후 시험을 건너뜁니다.")
        return
    puuid, first = r["data"]["puuid"], r["data"]["match_ids"][0]

    print("\n[get_match_detail] 상세정보 조회 F3003 — 후보 Tool 의 식별자로 이어서 호출")
    d = run_tool("get_match_detail", {"match_id": first, "puuids": [puuid]})
    show("정상", d, lambda x: {"queue_id": x["queue_id"], "set": x["set_number"],
                               "played_at": x["played_at"], "cached": x["cached"],
                               "placement": x["players"][0]["placement"],
                               "time_sec": x["players"][0]["time_eliminated_sec"],
                               "partner_group_id": x["players"][0]["partner_group_id"],
                               "traits": [t["name_ko"] for t in x["players"][0]["traits"]][:4]})
    show("다시 호출 (캐시)", run_tool("get_match_detail", {"match_id": first, "puuids": [puuid]}),
         lambda x: {"cached": x["cached"]})
    show("없는 매치", run_tool("get_match_detail", {"match_id": "KR_0", "puuids": [puuid]}))
    show("친구 없음", run_tool("get_match_detail", {"match_id": first, "puuids": [puuid, "없는-puuid"]}))
    show("빈 puuids", run_tool("get_match_detail", {"match_id": first, "puuids": []}))

    print("\n[get_rank] 랭크 조회")
    show("솔로", run_tool("get_rank", {"puuid": puuid}))
    show("더블업", run_tool("get_rank", {"puuid": puuid, "mode": "duo"}))
    show("잘못된 mode", run_tool("get_rank", {"puuid": puuid, "mode": "ranked"}))

    print("\n[search_guide_videos] 보조 정보 검색 F3004")
    set_no = d["data"]["set_number"] if d["ok"] else 18
    keywords = ["시비르"]                         # 기본값: 최근 공략 영상이 많은 핵심 유닛
    if d["ok"]:
        me = d["data"]["players"][0]
        carry = max(me["units"], key=lambda u: (u["item_count"], u["star"] or 0), default=None)
        if carry and carry["name_ko"]:
            keywords = [carry["name_ko"]]         # 실제 판의 핵심 유닛 (아이템이 가장 많은 유닛)
    show(f"내 판 핵심 유닛 {keywords}", run_tool("search_guide_videos",
         {"keywords": keywords, "set_number": set_no}),
         lambda x: {"query": x["query"], "count": len(x["videos"]),
                    "titles": [v["title"][:30] for v in x["videos"]], "cached": x["cached"]})
    show("정상 ['시비르']", run_tool("search_guide_videos", {"keywords": ["시비르"], "set_number": set_no}),
         lambda x: {"count": len(x["videos"]), "first": x["videos"][0]["title"][:40]})
    show("결과 없음", run_tool("search_guide_videos",
                             {"keywords": ["존재하지않는덱qzx"], "set_number": set_no}))
    show("키 없음", without_env("YOUTUBE_API_KEY", lambda: run_tool(
        "search_guide_videos", {"keywords": ["새로운검색어테스트"], "set_number": set_no})))
    show("빈 키워드", run_tool("search_guide_videos", {"keywords": [], "set_number": set_no}))

    print("\n[run_tool]")
    show("없는 Tool", run_tool("book_ticket", {}))


if __name__ == "__main__":
    main()
