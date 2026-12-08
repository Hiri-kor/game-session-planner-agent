"""외부 API 호출 — HTTP 상태를 실패 코드로 바꾼다.

반환: (body, None) 또는 (None, fail(...)).
requests 의 예외 원문에는 키가 든 URL 이 섞일 수 있어 그대로 내보내지 않는다.
"""
import requests

from . import base
from .config import TIMEOUT


def _retry_after(res) -> int | None:
    try:
        return int(res.headers.get("Retry-After", ""))
    except ValueError:
        return None


def get_json(url: str, *, headers=None, params=None, service: str):
    try:
        res = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
    except requests.Timeout:
        return None, base.fail(base.UPSTREAM_ERROR, f"{service} 응답이 늦습니다. 잠시 후 다시 시도해 주세요.")
    except requests.RequestException:
        return None, base.fail(base.UPSTREAM_ERROR, f"{service}에 연결하지 못했습니다.")

    try:
        body = res.json()
    except ValueError:
        body = None

    code = res.status_code
    if code == 200:
        return body, None
    if code == 429:
        wait = _retry_after(res)
        return None, base.fail(base.RATE_LIMIT,
                               f"{service} 호출 한도를 넘었습니다."
                               + (f" {wait}초 뒤 다시 시도해 주세요." if wait else ""),
                               retry_after=wait)
    if code in (401, 403):
        return None, base.fail(base.INVALID_KEY,
                               f"{service} API 키가 없거나 만료되었습니다. 키 설정을 확인해 주세요.")
    if code == 404:
        return None, base.fail(base.NOT_FOUND, f"{service}에서 대상을 찾지 못했습니다.")
    if code == 400:
        return None, base.fail(base.BAD_ARGUMENT, f"{service}가 요청 형식을 받아들이지 않았습니다.")
    return None, base.fail(base.UPSTREAM_ERROR, f"{service} 서버 오류입니다. (HTTP {code})")
