"""Invitaciones: un enlace para que alguien vea el armario sin poder tocar nada.

Dos partes:
- `/api/invites`: las gestiona el dueño desde Ajustes (crear, ver quién entra, revocar, borrar). Esta parte NO
  sale a internet (ver `main.public_gate`).
- `/api/guest/{token}`: lo único que ve la invitada. Solo lectura y solo lo justo de cada prenda: sin notas,
  usos, lavadora, foto de la etiqueta, IA ni nada de Compras. Las fotos se sirven por aquí y no por `/media`,
  comprobando que son de una prenda que se enseña.
"""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import catalog, config
from ..db import get_db
from ..models import Garment, Invite, now_utc
from ..schemas import Color
from ..services import storage

router = APIRouter(prefix="/api", tags=["invitaciones"])

# Duraciones que se ofrecen; None = permanente. Se acepta cualquier número de días entre 1 y un año.
MAX_DAYS = 365
# Dos visitas cuentan como una si llegan con menos de esto de diferencia (recargar no suma).
VISIT_GAP = timedelta(minutes=30)
NOT_VALID = "Esta invitación ya no es válida. Pide un enlace nuevo."


def _aware(moment: datetime | None) -> datetime | None:
    """SQLite devuelve las fechas sin zona: son UTC."""
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


def _status(invite: Invite, now: datetime) -> str:
    if invite.revoked_at is not None:
        return "revocada"
    expires = _aware(invite.expires_at)
    if expires is not None and expires <= now:
        return "caducada"
    return "activa"


def invite_url(token: str) -> str:
    return f"{config.PUBLIC_URL}/ver/{token}"


# --- Lo que gestiona el dueño ---


class InviteIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    days: int | None = Field(default=None, ge=1, le=MAX_DAYS)  # None = permanente

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Escribe para quién es")
        return value


class InviteOut(BaseModel):
    id: int
    name: str
    url: str
    status: str  # activa · caducada · revocada
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    last_seen_at: datetime | None
    visits: int


def _invite_out(invite: Invite, now: datetime) -> InviteOut:
    return InviteOut(
        id=invite.id,
        name=invite.name,
        url=invite_url(invite.token),
        status=_status(invite, now),
        created_at=_aware(invite.created_at),
        expires_at=_aware(invite.expires_at),
        revoked_at=_aware(invite.revoked_at),
        last_seen_at=_aware(invite.last_seen_at),
        visits=invite.visits or 0,
    )


def _invite_or_404(db: Session, invite_id: int) -> Invite:
    invite = db.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(404, "Esa invitación no existe")
    return invite


@router.get("/invites", response_model=list[InviteOut])
def list_invites(db: Session = Depends(get_db)):
    now = now_utc()
    invites = db.scalars(select(Invite).order_by(Invite.created_at.desc(), Invite.id.desc()))
    return [_invite_out(i, now) for i in invites]


@router.post("/invites", response_model=InviteOut, status_code=201)
def create_invite(body: InviteIn, db: Session = Depends(get_db)):
    now = now_utc()
    invite = Invite(
        name=body.name,
        token=secrets.token_urlsafe(24),  # 32 caracteres: imposible de adivinar
        created_at=now,
        expires_at=now + timedelta(days=body.days) if body.days else None,
    )
    db.add(invite)
    db.commit()
    return _invite_out(invite, now)


@router.post("/invites/{invite_id}/revoke", response_model=InviteOut)
def revoke_invite(invite_id: int, db: Session = Depends(get_db)):
    invite = _invite_or_404(db, invite_id)
    if invite.revoked_at is None:
        invite.revoked_at = now_utc()
        db.commit()
    return _invite_out(invite, now_utc())


@router.delete("/invites/{invite_id}", status_code=204)
def delete_invite(invite_id: int, db: Session = Depends(get_db)):
    """Borrar la quita de la lista y, claro, el enlace deja de funcionar."""
    db.delete(_invite_or_404(db, invite_id))
    db.commit()


# --- Lo que ve la invitada ---


class GuestPhoto(BaseModel):
    url: str
    thumb_url: str


class GuestGarment(BaseModel):
    id: int
    name: str
    type: str
    category: str
    color_primary: Color
    colors_secondary: list[Color]
    pattern: str
    style: str
    season: str
    brand: str | None
    size: str | None
    details: str
    fit: str | None
    closure: str | None
    hood: bool
    thickness: str | None
    cover: GuestPhoto
    photos: list[GuestPhoto]  # la portada primero


class GuestView(BaseModel):
    guest: str  # para quién es la invitación
    expires_at: datetime | None
    categories: dict[str, str]
    seasons: dict[str, str]
    garments: list[GuestGarment]


def _valid_invite(db: Session, token: str) -> Invite:
    invite = db.scalar(select(Invite).where(Invite.token == token)) if 16 <= len(token) <= 64 else None
    if invite is None or _status(invite, now_utc()) != "activa":
        raise HTTPException(404, NOT_VALID)
    return invite


def _visible_garments():
    """Lo que se enseña: todo el armario menos lo pedido que aún no ha llegado."""
    return select(Garment).where(Garment.on_order.is_not(True))


def _garment_photos(g: Garment) -> list[str]:
    """Fotos que puede ver la invitada (nunca la de la etiqueta), la portada primero."""
    ordered = [g.photo_pair, g.photo_front, g.photo_back, g.photo_extra]
    seen: list[str] = []
    for photo in ordered:
        if photo and photo not in seen:
            seen.append(photo)
    return seen


def _guest_photo(token: str, photo_id: str) -> GuestPhoto:
    base = f"/api/guest/{token}/photos/{photo_id}"
    return GuestPhoto(url=f"{base}.webp", thumb_url=f"{base}_thumb.webp")


def _guest_garment(g: Garment, token: str) -> GuestGarment:
    photos = [_guest_photo(token, p) for p in _garment_photos(g)]
    return GuestGarment(
        id=g.id,
        name=g.name,
        type=g.type,
        category=g.category,
        color_primary=Color(name=g.color_primary, hex=g.color_primary_hex),
        colors_secondary=[Color(**c) for c in (g.colors_secondary or [])],
        pattern=g.pattern,
        style=g.style,
        season=g.season,
        brand=g.brand,
        size=g.size,
        details=g.details or "",
        fit=g.fit,
        closure=g.closure,
        hood=bool(g.hood),
        thickness=g.thickness,
        cover=photos[0],
        photos=photos,
    )


@router.get("/guest/{token}", response_model=GuestView)
def guest_view(token: str, db: Session = Depends(get_db)):
    invite = _valid_invite(db, token)
    now = now_utc()
    last = _aware(invite.last_seen_at)
    if last is None or now - last >= VISIT_GAP:
        invite.visits = (invite.visits or 0) + 1
    invite.last_seen_at = now
    db.commit()
    garments = db.scalars(_visible_garments().order_by(Garment.created_at.desc(), Garment.id.desc()))
    return GuestView(
        guest=invite.name,
        expires_at=_aware(invite.expires_at),
        categories=catalog.CATEGORIES,
        seasons=catalog.SEASONS,
        garments=[_guest_garment(g, invite.token) for g in garments],
    )


@router.get("/guest/{token}/photos/{filename}", include_in_schema=False)
def guest_photo(token: str, filename: str, db: Session = Depends(get_db)):
    _valid_invite(db, token)
    if not filename.endswith(".webp"):
        raise HTTPException(404)
    stem = filename[: -len(".webp")]
    thumb = stem.endswith("_thumb")
    photo_id = stem[: -len("_thumb")] if thumb else stem
    try:
        path = storage.thumb_path(photo_id) if thumb else storage.photo_path(photo_id)
    except storage.InvalidPhoto:
        raise HTTPException(404) from None
    # Solo fotos de una prenda que se enseña (ni la etiqueta ni las de Compras o de análisis a medias).
    shown = {
        p
        for g in db.scalars(
            _visible_garments().where(
                or_(
                    Garment.photo_front == photo_id,
                    Garment.photo_back == photo_id,
                    Garment.photo_extra == photo_id,
                    Garment.photo_pair == photo_id,
                )
            )
        )
        for p in _garment_photos(g)
    }
    if photo_id not in shown or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})
