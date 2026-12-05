from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from pathlib import Path
from contextlib import asynccontextmanager
from .core.config import get_settings, data_path

from .api.router import api_router

_root = Path(__file__).resolve().parent.parent.parent
FRONTEND_ROOT = _root / "frontend"
FRONTEND_PATH = FRONTEND_ROOT / "index.html"
DATA_ROOT = data_path()
DATA_ROOT.mkdir(parents=True, exist_ok=True)

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(application):
    from .services.document_store import document_jobs
    import asyncio
    jobs=document_jobs()
    from .db.database import Base, engine
    from .models import historical_event, map_quiz_question, map_quiz_session, map_quiz_answer, user_map_progress, user, quiz_history
    Base.metadata.create_all(bind=engine)
    from .services.seed_map_data import seed_events
    seed_events()
    from .services.seed_admin import seed_admin
    seed_admin()
    yield
    await asyncio.to_thread(jobs.close)
    document_jobs.cache_clear()
    from .db.database import engine
    engine.dispose()

app = FastAPI(
    title="CobraQ API",
    description="Hệ thống ôn tập thông minh — FastAPI backend",
    version="3.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")


@app.get("/")
@app.get("/mission-map", include_in_schema=False)
def root():
    if FRONTEND_PATH.exists():
        return FileResponse(FRONTEND_PATH, headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"})
    return {
        "name": "CobraQ API",
        "version": "3.0.0",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/map")
def map_page():
    return FileResponse(FRONTEND_ROOT / "pages/map.html", headers={"Referrer-Policy":"strict-origin-when-cross-origin"})


@app.get("/assets/history12/page/{page_number}")
def history12_page(page_number: int):
    from fastapi import HTTPException
    if not 1 <= page_number <= 200:
        raise HTTPException(404,"Trang khong hop le")
    path = _root / "outputs/cobraq_ocr_review/pages" / f"page_{page_number:03d}.jpg"
    if not path.is_file():
        raise HTTPException(404,"Chua co anh trang sach")
    return FileResponse(path,media_type="image/jpeg")


@app.get("/health")
def health():
    return {"status": "ok", "profile": get_settings().profile,
            "external_ai_enabled": get_settings().external_ai_enabled}


@app.get("/research-ui.js", include_in_schema=False)
def research_ui():
    return FileResponse(FRONTEND_ROOT / "js/research.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return FileResponse(FRONTEND_ROOT / "assets/favicon.svg", media_type="image/svg+xml")


app.mount("/assets", StaticFiles(directory=FRONTEND_ROOT), name="frontend-assets")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
