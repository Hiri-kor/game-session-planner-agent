"""Tool 공통 약속 — 성공도 실패도 같은 모양으로 돌려준다 (F3001)

    { "ok": true,  "data": {...} }
    { "ok": false, "error": { "code": "...", "message": "...", ...추가 정보 } }

Tool 은 예외를 밖으로 던지지 않는다. message 에는 오류 원문(키가 섞인 URL 등)을 넣지 않는다.
"""
from dataclasses import dataclass
from typing import Callable

# 실패 코드 — docs/01_기획_도메인_시나리오_Tool.md 2.3절
BAD_ARGUMENT = "BAD_ARGUMENT"      # 입력이 규격과 다름
INVALID_KEY = "INVALID_KEY"        # 키 없음 · 만료 · 틀림
RATE_LIMIT = "RATE_LIMIT"          # 호출 한도 초과 (429, YouTube 할당량)
NOT_FOUND = "NOT_FOUND"            # 대상 없음
NO_DATA = "NO_DATA"                # 조회는 됐지만 결과가 비었음
NO_RANK = "NO_RANK"                # 해당 랭크 배치 전
NOT_TOGETHER = "NOT_TOGETHER"      # 매치에 지정한 친구가 없음
UPSTREAM_ERROR = "UPSTREAM_ERROR"  # 외부 API 무응답 · 서버 오류
NO_INDEX = "NO_INDEX"              # 지식 색인이 아직 없음 (RAG)


def ok(data: dict) -> dict:
    return {"ok": True, "data": data}


def fail(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


@dataclass
class Tool:
    name: str             # 이름표
    description: str      # 언제 쓰는지 (모델이 읽는다)
    parameters: dict      # 입력 규격 (JSON Schema)
    func: Callable        # 실제로 일하는 함수
    kind: str = "external"  # external: 외부 API 툴 / local: 로컬 서버 API 툴

    def run(self, **kwargs) -> dict:
        try:
            return self.func(**kwargs)
        except TypeError:
            return fail(BAD_ARGUMENT, "입력값이 Tool 규격과 다릅니다.")
        except Exception:
            return fail(UPSTREAM_ERROR, "Tool 실행 중 오류가 발생했습니다.")
