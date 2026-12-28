"""El web-backend no verifica JWT de Supabase: su única credencial es la cookie de sesión del cliente final."""

import secrets
import time
import uuid

import jwt

from web_backend.tests.soporte import http
from web_backend.tests.test_reservas_unitario import _escenario


async def test_un_bearer_jwt_valido_no_autentica_nada():
    app, _ = _escenario()
    secreto = secrets.token_urlsafe(48)
    claims = {"sub": str(uuid.uuid4()), "aud": "authenticated", "role": "authenticated", "exp": int(time.time()) + 300}
    encabezados = {"Authorization": "Bearer " + jwt.encode(claims, secreto, algorithm="HS256")}
    r = await http(app).get("/negocios/sol/mis-turnos", headers=encabezados)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    r = await http(app).get("/negocios/sol/sesion", headers=encabezados)
    assert r.status_code == 401
