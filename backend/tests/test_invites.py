"""Invitaciones: enlace de solo lectura para enseñar el armario, y el cierre de todo lo demás desde fuera."""
from datetime import timedelta

from app.db import SessionLocal
from app.models import Invite

PUBLIC = {"host": "armario.ismaeloul.es"}


def _garment(client, photo_bytes, **overrides):
    analysis = client.post(
        "/api/garments/analyze",
        files={"front": ("f.jpg", photo_bytes, "image/jpeg"), "label": ("e.jpg", photo_bytes, "image/jpeg")},
        data={"skip_ai": "true"},
    ).json()
    body = {
        "name": "Bomber negra", "type": "chaqueta",
        "color_primary": {"name": "negro", "hex": "#111111"}, "colors_secondary": [],
        "pattern": "liso", "style": "casual", "details": "Cremallera", "season": "invierno",
        "brand": "Zara", "size": "M", "notes": "Nota privada",
        "photo_front": analysis["photo_front"]["id"],
        "photo_label": analysis["photo_label"]["id"],
    }
    body.update(overrides)
    res = client.post("/api/garments", json=body)
    assert res.status_code == 201, res.text
    return res.json()


def _invite(client, name="Laura", days=None):
    res = client.post("/api/invites", json={"name": name, "days": days})
    assert res.status_code == 201, res.text
    return res.json()


def _token(invite):
    return invite["url"].rsplit("/", 1)[1]


def test_crear_listar_y_ver_como_invitada(client, photo_bytes):
    garment = _garment(client, photo_bytes)
    invite = _invite(client, "Laura")
    assert invite["url"].startswith("https://armario.ismaeloul.es/ver/")
    assert invite["status"] == "activa" and invite["expires_at"] is None

    view = client.get(f"/api/guest/{_token(invite)}", headers=PUBLIC)
    assert view.status_code == 200
    data = view.json()
    assert data["guest"] == "Laura"
    (g,) = data["garments"]
    assert g["name"] == "Bomber negra" and g["size"] == "M"
    # Nada privado: ni notas, ni usos, ni lavadora, ni la foto de la etiqueta.
    for private in ("notes", "wear_count", "in_laundry", "photo_label", "ai_provider", "store_url"):
        assert private not in g
    assert len(g["photos"]) == 1
    # La foto se ve por la ruta de la invitación, también desde fuera.
    assert client.get(g["cover"]["url"], headers=PUBLIC).status_code == 200
    assert client.get(g["cover"]["thumb_url"], headers=PUBLIC).status_code == 200
    # La de la etiqueta no, aunque se conozca su id.
    label_url = g["cover"]["url"].replace(garment["photo_front"]["id"], garment["photo_label"]["id"])
    assert client.get(label_url, headers=PUBLIC).status_code == 404

    listed = client.get("/api/invites").json()
    assert listed[0]["visits"] == 1 and listed[0]["last_seen_at"] is not None


def test_recargar_no_suma_visitas(client):
    token = _token(_invite(client))
    client.get(f"/api/guest/{token}")
    client.get(f"/api/guest/{token}")
    assert client.get("/api/invites").json()[0]["visits"] == 1


def test_revocar_y_borrar(client, photo_bytes):
    invite = _invite(client)
    token = _token(invite)
    revoked = client.post(f"/api/invites/{invite['id']}/revoke").json()
    assert revoked["status"] == "revocada"
    res = client.get(f"/api/guest/{token}")
    assert res.status_code == 404 and "ya no es válida" in res.json()["detail"]

    assert client.delete(f"/api/invites/{invite['id']}").status_code == 204
    assert client.get("/api/invites").json() == []


def test_invitacion_temporal_caduca(client):
    invite = _invite(client, days=7)
    assert invite["expires_at"] is not None
    token = _token(invite)
    assert client.get(f"/api/guest/{token}").status_code == 200
    with SessionLocal() as db:
        row = db.get(Invite, invite["id"])
        row.expires_at = row.created_at - timedelta(minutes=1)
        db.commit()
    assert client.get(f"/api/guest/{token}").status_code == 404
    assert client.get("/api/invites").json()[0]["status"] == "caducada"


def test_datos_de_la_invitacion_validados(client):
    assert client.post("/api/invites", json={"name": "   "}).status_code == 422
    assert client.post("/api/invites", json={"name": "Laura", "days": 0}).status_code == 422
    assert client.post("/api/invites", json={"name": "Laura", "days": 400}).status_code == 422


def test_token_inventado_no_entra(client):
    assert client.get("/api/guest/" + "x" * 32).status_code == 404
    assert client.get("/api/guest/" + "x" * 32 + "/photos/abc.webp").status_code == 404


def test_lo_pedido_que_no_ha_llegado_no_se_ensena(client, photo_bytes):
    _garment(client, photo_bytes, name="Ya en casa")
    pending = _garment(client, photo_bytes, name="Por llegar")
    client.patch(f"/api/garments/{pending['id']}", json={"on_order": True})
    names = [g["name"] for g in client.get(f"/api/guest/{_token(_invite(client))}").json()["garments"]]
    assert names == ["Ya en casa"]


def test_desde_fuera_solo_se_ve_lo_de_invitada(client, photo_bytes):
    garment = _garment(client, photo_bytes)
    token = _token(_invite(client))
    # Desde casa todo sigue igual.
    assert client.get("/api/garments").status_code == 200
    # Desde fuera (por el dominio o por Cloudflare), nada del resto de la app.
    for headers in (PUBLIC, {"cf-connecting-ip": "203.0.113.5"}, {"host": "Armario.Ismaeloul.es:443"}):
        assert client.get("/api/garments", headers=headers).status_code == 404
        assert client.get("/api/settings", headers=headers).status_code == 404
        assert client.get("/api/invites", headers=headers).status_code == 404
        assert client.post("/api/invites", json={"name": "Intruso"}, headers=headers).status_code == 404
        assert client.get(garment["photo_front"]["url"], headers=headers).status_code == 404  # /media
        assert client.get("/docs", headers=headers).status_code == 404
        assert client.get("/openapi.json", headers=headers).status_code == 404
        assert client.get("/", headers=headers).status_code == 404
        assert client.get(f"/api/guest/{token}", headers=headers).status_code == 200
    # Ni siquiera la API de invitada acepta cambios.
    assert client.delete(f"/api/guest/{token}", headers=PUBLIC).status_code == 404
    res = client.get(f"/api/guest/{token}", headers=PUBLIC)
    assert res.headers["referrer-policy"] == "no-referrer"
