"""TFT 지식 색인 만들기 (F3022)

실행 (프로젝트 루트에서):
    .venv/Scripts/python scripts/build_index.py --set 18

· 세트 18 공식 패치 노트(ko-kr)와 위키백과 '전략적 팀 전투' 문서를 가져와 나누고,
  GMS 임베딩으로 backend/data/chroma 에 색인한다 (커밋 제외).
· 다시 실행하면 색인을 새로 만든다.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app import rag  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", type=int, required=True, help="색인할 세트 번호 (예: 18)")
    args = ap.parse_args()

    docs = rag.fetch_patch_notes(args.set)
    print(f"패치 노트 {len(docs)}개: {[d['title'] for d in docs]}")
    wiki = rag.fetch_wikipedia()
    print(f"위키백과 {len(wiki)}개")
    if not docs and not wiki:
        sys.exit("가져온 문서가 없습니다.")
    n = rag.build(docs + wiki)
    print(f"색인 완료: 조각 {n}개 → {rag.INDEX_DIR}")


if __name__ == "__main__":
    main()
