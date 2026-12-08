"""FastAPI 앱 — 라우터 등록, CORS, 로깅 Agent 연결 (F3017)

실행 (backend 폴더에서):
    uvicorn app.main:app --reload            # http://localhost:8000/docs

로깅 Agent 없이 실행 (메인 Agent가 구독자 없이도 동작하는지 확인, 검증 4.3):
    LOGGING_AGENT=off uvicorn app.main:app
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import settings
from .api import assets, calendar, chat, logs, plans
from .events import bus
from .logging_agent import logging_agent


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.LOGGING_AGENT_ENABLED:
        logging_agent.start(bus)          # 메인 Agent는 이 연결을 모른다
    yield
    logging_agent.stop()


app = FastAPI(title="TFT 세션 플래너", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    """입력 오류는 어느 필드가 틀렸는지만 알린다."""
    fields = [".".join(str(x) for x in e["loc"][1:]) for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "입력 형식이 맞지 않습니다.", "fields": fields})


@app.exception_handler(Exception)
async def unexpected_error(_: Request, __: Exception):
    """예상하지 못한 오류의 상세 내용은 화면에 내보내지 않는다 (NF3002)."""
    return JSONResponse(status_code=500, content={"detail": "서버에서 문제가 생겼습니다. 잠시 후 다시 시도해 주세요."})


@app.get("/api/health", tags=["system"])
def health():
    return {"status": "ok", "logging_agent": logging_agent.running, "subscribers": bus.subscriber_count,
            "arch": settings.AGENT_ARCH, "worker_llm": settings.WORKER_LLM, "calendar": settings.CALENDAR_BACKEND}


app.include_router(chat.router)
app.include_router(plans.router)
app.include_router(logs.router)
app.include_router(calendar.router)
app.include_router(assets.router)
