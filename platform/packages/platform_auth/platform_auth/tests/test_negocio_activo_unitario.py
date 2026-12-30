"""El negocio activo se resuelve por request y se valida en vivo; la regla de MFA es de la cuenta."""

import dataclasses
import secrets
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest

from platform_auth import (
    IdentidadJWT,
    MFARequerida,
    NegocioInvalido,
    NegocioNoDisponible,
    NegocioNoElegido,
    NoAutenticado,
    VerificadorJWT,
    exigir_mfa,
    identificar_dashboard,
    sesion_dashboard_en_vivo,
)

AUD = "authenticated"
SECRETO = secrets.token_urlsafe(48)
USUARIO, NEGOCIO_A, NEGOCIO_B = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _verificador():
    return VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO)


def _token(**extra):
    claims = {"sub": str(USUARIO), "aud": AUD, "role": "authenticated", "exp": int(time.time()) + 600, "aal": "aal1"}
    claims.update({"tiene_negocio": True, **extra})
    return jwt.encode(claims, SECRETO, algorithm="HS256")


class Conn:
    """`negocios`: las pertenencias vigentes de la cuenta. `filas`: el estado vivo de cada negocio."""

    def __init__(self, negocios=(NEGOCIO_A,), filas=None):
        self.negocios = list(negocios)
        vigente = {"status": "active", "is_owner": False, "is_active": True, "aceptada": True}
        self.filas = {n: dict(vigente) for n in negocios} if filas is None else filas
        self.sentencias = []

    async def execute(self, sql, *args):
        self.sentencias.append((sql, args))

    async def fetch(self, sql, *args):
        self.sentencias.append((sql, args))
        return [{"tenant_id": n} for n in self.negocios]

    async def fetchrow(self, sql, *args):
        self.sentencias.append((sql, args))
        return self.filas.get(args[0])


def _identidad(negocio=None, **extra):
    return identificar_dashboard(_token(**extra), verificador=_verificador(), negocio=negocio, estado=SimpleNamespace())


def test_la_identidad_no_lleva_tenant_id_y_un_token_viejo_con_el_claim_se_ignora():
    nombres = {c.name for c in dataclasses.fields(IdentidadJWT)}
    assert "tenant_id" not in nombres and "tiene_negocio" in nombres
    identidad = _verificador().verificar(_token(tenant_id="no-es-un-uuid"))
    assert identidad.tiene_negocio is True


@pytest.mark.parametrize("claim", [False, None, "true", 1])
def test_una_cuenta_sin_tiene_negocio_es_401(claim):
    with pytest.raises(NoAutenticado):
        identificar_dashboard(_token(tiene_negocio=claim, tenant_id=str(NEGOCIO_A)), verificador=_verificador())


@pytest.mark.parametrize("valor", ["", "abc", "123", f"{NEGOCIO_A},{NEGOCIO_B}"])
def test_un_header_que_no_es_un_uuid_es_422(valor):
    with pytest.raises(NegocioInvalido) as error:
        _identidad(valor)
    assert error.value.status_code == 422


def test_sin_token_valido_no_se_mira_el_header():
    with pytest.raises(NoAutenticado):
        identificar_dashboard("basura", verificador=_verificador(), negocio="abc")


async def test_con_header_valida_ese_negocio_en_vivo_y_fija_el_contexto():
    conn = Conn(negocios=(NEGOCIO_A, NEGOCIO_B))
    identidad = _identidad(str(NEGOCIO_B))
    sesion = await sesion_dashboard_en_vivo(conn, identidad)
    assert sesion.tenant_id == NEGOCIO_B == identidad.negocio_activo


async def test_sin_header_y_con_una_sola_pertenencia_usa_esa_y_fija_el_contexto():
    conn = Conn(negocios=(NEGOCIO_A,))
    identidad = _identidad()
    sesion = await sesion_dashboard_en_vivo(conn, identidad)
    assert sesion.tenant_id == NEGOCIO_A == identidad.negocio_activo
    contexto = [a for s, a in conn.sentencias if "set_config('app.current_tenant_id'" in s]
    assert contexto == [(str(NEGOCIO_A), str(USUARIO))]


async def test_sin_header_y_con_varias_pertenencias_es_409():
    identidad = _identidad()
    with pytest.raises(NegocioNoElegido) as error:
        await sesion_dashboard_en_vivo(Conn(negocios=(NEGOCIO_A, NEGOCIO_B)), identidad)
    assert (error.value.status_code, error.value.codigo) == (409, "negocio_no_elegido")
    assert identidad.negocio_activo is None


async def test_sin_header_y_sin_pertenencias_vigentes_es_403():
    with pytest.raises(NegocioNoDisponible):
        await sesion_dashboard_en_vivo(Conn(negocios=()), _identidad())


_VIGENTE = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}


@pytest.mark.parametrize(
    "fila",
    [
        None,  # inexistente
        {**_VIGENTE, "is_owner": None, "is_active": None, "aceptada": False},  # ajeno
        {**_VIGENTE, "status": "suspended"},
        {**_VIGENTE, "is_active": False},
        {**_VIGENTE, "aceptada": False},  # invitación sin aceptar
    ],
)
async def test_un_negocio_que_no_se_puede_usar_da_siempre_el_mismo_403(fila):
    identidad = _identidad(str(NEGOCIO_A))
    with pytest.raises(NegocioNoDisponible) as error:
        await sesion_dashboard_en_vivo(Conn(filas={NEGOCIO_A: fila}), identidad)
    assert (error.value.status_code, error.value.codigo, error.value.mensaje) == (
        403,
        NegocioNoDisponible.codigo,
        NegocioNoDisponible.mensaje,
    )
    assert identidad.negocio_activo is None


# --- Regla de cuenta del MFA: owner en CUALQUIER negocio, factor verificado o platform admin exigen aal2 en todos -----


@pytest.mark.parametrize(
    ("claim_owner", "has_mfa", "negocio", "es_owner_vivo", "exige"),
    [
        (True, False, "A", True, True),  # owner en A y staff en B: entrando a A
        (True, False, "B", False, True),  # ... y entrando a B, donde es staff
        (False, False, "B", False, False),  # staff en ambos sin factor
        (False, True, "A", False, True),  # staff en ambos con factor
        (False, False, "A", True, True),  # ascenso en vivo posterior al token
    ],
)
async def test_matriz_de_mfa_por_cuenta(claim_owner, has_mfa, negocio, es_owner_vivo, exige):
    elegido = NEGOCIO_A if negocio == "A" else NEGOCIO_B
    filas = {elegido: {**_VIGENTE, "is_owner": es_owner_vivo}}

    async def operar(aal):
        identidad = _identidad(str(elegido), is_owner=claim_owner, has_mfa=has_mfa, aal=aal)
        return await sesion_dashboard_en_vivo(Conn(filas=filas), identidad)

    if exige:
        with pytest.raises(MFARequerida):
            await operar("aal1")
    else:
        assert (await operar("aal1")).is_owner is False
    assert (await operar("aal2")).tenant_id == elegido


def test_aal1_sin_factor_de_un_platform_admin_tambien_exige_aal2():
    identidad = _verificador().verificar(_token(is_platform_admin=True))
    with pytest.raises(MFARequerida):
        exigir_mfa(identidad)
