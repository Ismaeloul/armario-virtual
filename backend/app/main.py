import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from sqlalchemy import select

from . import config
from .db import SessionLocal, init_db
from .models import Garment, ShopItem
from .routers import garments, invites, settings, shop, taste, today
from .services import shopping, storage


def referenced_photos() -> set[str]:
    """Las fotos que tienen dueño: las de las prendas y las de las propuestas de Compras."""
    with SessionLocal() as db:
        referenced = {
            photo
            for row in db.execute(select(Garment.photo_front, Garment.photo_back, Garment.photo_extra, Garment.photo_label,
                                         Garment.photo_pair))
            for photo in row
            if photo
        }
        # Ni las de la cámara que se guardan al cambiarlas por las «de tienda».
        referenced.update(
            photo for camera in db.scalars(select(Garment.photos_camera)) for photo in (camera or {}).values() if photo
        )
        # Las fotos de las propuestas de Compras tampoco son huérfanas.
        referenced.update(photo for photos in db.scalars(select(ShopItem.photos)) for photo in photos or [])
    return referenced


def _cleanup_orphan_photos() -> None:
    """Al arrancar: fuera las fotos de análisis que nunca se guardaron como prenda."""
    removed = storage.cleanup_orphans(referenced_photos())
    if removed:
        logging.getLogger("armario").info("Fotos huérfanas borradas: %s", removed)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.ensure_dirs()
    init_db()
    _cleanup_orphan_photos()
    if config.SHOP_AUTO:
        shopping.start_scheduler()
    yield
    shopping.stop_scheduler()


app = FastAPI(title="Armario virtual", lifespan=lifespan)

if config.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(garments.router)
app.include_router(settings.router)
app.include_router(today.router)
app.include_router(taste.router)
app.include_router(shop.router)
app.include_router(invites.router)

# Lo único que se deja ver desde fuera: la página de invitada, su API y los archivos del frontend.
_PUBLIC_PREFIXES = ("/ver/", "/api/guest/", "/assets/", "/icons/")
_PUBLIC_FILES = {"/manifest.webmanifest", "/favicon.ico"}


def is_public_request(request: Request) -> bool:
    """Si la petición viene de internet: por el nombre público o por pasar por Cloudflare."""
    if "cf-connecting-ip" in request.headers or "cf-ray" in request.headers:
        return True
    for header in ("host", "x-forwarded-host"):
        host = request.headers.get(header, "").split(",")[0].strip().lower()
        if host.startswith("["):  # IPv6 con puerto: [::1]:8000
            host = host.split("]")[0] + "]"
        else:
            host = host.split(":")[0]
        if host and host in config.PUBLIC_HOSTS:
            return True
    return False


@app.middleware("http")
async def public_gate(request: Request, call_next):
    """La app no tiene login: lo que llega de internet solo puede ver lo de las invitaciones (solo lectura)."""
    if is_public_request(request):
        path = request.url.path
        allowed = path.startswith(_PUBLIC_PREFIXES) or path in _PUBLIC_FILES
        if not allowed or (path.startswith("/api/") and request.method not in ("GET", "HEAD")):
            return PlainTextResponse("No encontrado", status_code=404)
    response = await call_next(request)
    if request.url.path.startswith(("/ver/", "/api/guest/")):
        # Que el enlace secreto no se vaya en el «Referer» a ningún sitio y que no lo indexen.
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response




@app.get("/api/health")
def health():
    return {"status": "ok"}


config.ensure_dirs()
app.mount("/media", StaticFiles(directory=config.PHOTOS_DIR), name="media")


# Un solo contenedor: si existe el build del frontend, FastAPI lo sirve también.
if config.FRONTEND_DIST.is_dir():
    assets = config.FRONTEND_DIST / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "media/")):
            raise HTTPException(404)
        candidate = (config.FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and config.FRONTEND_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(config.FRONTEND_DIST / "index.html")
