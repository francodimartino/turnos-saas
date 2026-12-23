"""Denunciar un negocio contra Postgres real con el rol `web_reservas` (no superusuario).

Lo que el doble en memoria no puede probar: los topes con la función real de la base (conteo por hash, poda, grants),
la concurrencia con conexiones reales distintas y que denunciar a un negocio no toca nada de otro ni de ninguno.
"""

import asyncio
import re
import uuid

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend import reportes  # noqa: E402
from web_backend.app import crear_app  # noqa: E402
from web_backend.tests import test_integracion_acceso as _acceso  # noqa: E402
from web_backend.tests.soporte import CLAVE_HMAC, ORIGEN, config_prueba, http  # noqa: E402
from web_backend.tests.soporte_acceso import EmailFalso, TurnstileFalso  # noqa: E402
from web_backend.tests.test_integracion import _PoolDeUnaConexion  # noqa: E402

# Los escenarios de la prueba de acceso (dos negocios activos y la app con el rol real) sirven tal cual.
escenario = _acceso.escenario
servicio = _acceso.servicio

IP = "203.0.113.10"
OTRA_IP = "198.51.100.7"
TABLAS_DE_NEGOCIO = ("audit_log", "sesiones_web", "codigos_web", "fallos_codigo_web", "end_customers")


async def _denunciar(app, slug, *, ip=IP, motivo="fraude", texto="Cobra señas y no atiende."):
    return await http(app).post(
        f"/negocios/{slug}/reportes",
        json={"motivo": motivo, "texto": texto, "turnstile_token": "captcha"},
        headers={"Origin": ORIGEN, "CF-Connecting-IP": ip},
    )


async def _filas_de_negocio(db, tenants) -> dict[str, int]:
    return {
        tabla: await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
        for tabla in TABLAS_DE_NEGOCIO
    }


async def test_denunciar_un_negocio_envia_el_aviso_y_no_toca_a_ningun_negocio(servicio, escenario, db_superuser):
    antes = await _filas_de_negocio(db_superuser, [escenario["a"], escenario["b"]])
    r = await _denunciar(servicio, escenario["slug_a"])
    assert r.status_code == 202 and r.json() == {"estado": "recibida"}
    (enviado,) = servicio.state.cliente_email.enviados
    assert enviado["destino"] == "seguridad@agendemos.ar"
    # Aislamiento: el aviso nombra solo al negocio denunciado, nunca al otro.
    assert "Estética Sol" in enviado["texto"] and "Barbería Luna" not in enviado["texto"] + enviado["asunto"]
    assert escenario["slug_b"] not in enviado["texto"]
    assert await _filas_de_negocio(db_superuser, [escenario["a"], escenario["b"]]) == antes


async def test_en_la_base_solo_quedan_hashes_de_los_topes_y_ni_la_ip_ni_el_texto(servicio, escenario, db_superuser):
    await _denunciar(servicio, escenario["slug_a"])
    filas = await db_superuser.fetch("select email_hash from public.pedidos_codigo_web_global")
    esperado = {
        reportes.hash_ip_denuncia(CLAVE_HMAC, IP),
        reportes.hash_ip_y_negocio_denuncia(CLAVE_HMAC, IP, escenario["slug_a"]),
    }
    assert {f["email_hash"] for f in filas} == esperado
    assert all(re.fullmatch(r"[0-9a-f]{64}", f["email_hash"]) for f in filas)


async def test_un_negocio_inexistente_responde_igual_y_no_envia_nada(servicio, escenario):
    real = await _denunciar(servicio, escenario["slug_a"])
    servicio.state.cliente_email.enviados.clear()
    inexistente = await _denunciar(servicio, f"no-existe-{uuid.uuid4().hex[:8]}", ip=OTRA_IP)
    assert (inexistente.status_code, inexistente.json()) == (real.status_code, real.json())
    assert servicio.state.cliente_email.enviados == []


async def test_el_tope_por_ip_se_cuenta_con_la_base_y_vale_entre_negocios(conectar_como, escenario):
    conn = await conectar_como("web_reservas")
    app = crear_app(
        config_prueba(limite_reportes_por_ip=2),
        pool=_PoolDeUnaConexion(conn),
        configurar_observabilidad=False,
        turnstile=TurnstileFalso([]),
        cliente_email=EmailFalso([]),
    )
    estados = [(await _denunciar(app, slug)).status_code for slug in (escenario["slug_a"], escenario["slug_b"])]
    assert estados == [202, 202]
    r = await _denunciar(app, escenario["slug_a"])
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    assert (await _denunciar(app, escenario["slug_a"], ip=OTRA_IP)).status_code == 202


async def test_el_mismo_negocio_denunciado_tres_veces_desde_una_ip_se_corta_a_la_tercera(servicio, escenario):
    estados = [(await _denunciar(servicio, escenario["slug_a"])).status_code for _ in range(3)]
    assert estados == [202, 202, 429]
    assert len(servicio.state.cliente_email.enviados) == 2


async def test_denuncias_simultaneas_de_una_ip_no_superan_el_tope(conectar_como, escenario):
    apps = []
    for _ in range(6):
        conn = await conectar_como("web_reservas")
        apps.append(
            crear_app(
                config_prueba(limite_reportes_por_ip=3),
                pool=_PoolDeUnaConexion(conn),
                configurar_observabilidad=False,
                turnstile=TurnstileFalso([]),
                cliente_email=EmailFalso([]),
            )
        )
    slugs = [escenario["slug_a"], escenario["slug_b"]] + [f"no-existe-{n}" for n in range(4)]
    respuestas = await asyncio.gather(*[_denunciar(app, slug) for app, slug in zip(apps, slugs, strict=True)])
    assert sorted(r.status_code for r in respuestas) == [202] * 3 + [429] * 3


async def test_el_rol_de_la_web_no_puede_leer_ni_escribir_el_registro_de_los_topes(conectar_como):
    import asyncpg

    conn = await conectar_como("web_reservas")
    for sentencia in (
        "select email_hash from public.pedidos_codigo_web_global",
        "delete from public.pedidos_codigo_web_global",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch(sentencia)
