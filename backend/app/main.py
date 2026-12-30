import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.db.session import Base, engine
from app.api.routes import router

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Nhom 1 - Lecturer Workload System", version="5.6")

raw_origins = os.getenv("ALLOWED_ORIGINS", "*").strip()
allow_origins = ["*"] if raw_origins == "*" else [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# Phuc vu luon frontend tren cung 1 cong / 1 link HTTPS
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if (FRONTEND_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/index.html", include_in_schema=False)
def serve_index_html():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/catalog.html", include_in_schema=False)
def serve_catalog_html():
    return FileResponse(str(FRONTEND_DIR / "catalog.html"))


@app.get("/updates.html", include_in_schema=False)
def serve_updates_html():
    return FileResponse(str(FRONTEND_DIR / "updates.html"))
