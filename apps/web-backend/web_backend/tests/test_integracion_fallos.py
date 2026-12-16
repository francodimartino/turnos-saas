"""Tope de intentos fallidos por IP al canjear un código, contra Postgres real con el rol `web_reservas`.

Lo que el doble en memoria no puede probar: el SQL de los dos conteos (con el corte del último código pedido y el
`Retry-After` exacto), los grants por columna y la RLS de `fallos_codigo_web`, la poda a la hora y, sobre todo, la
concurrencia con conexiones reales distintas: el lock por IP hace que canjes simultáneos no pasen el tope ni se
bloqueen entre sí.
"""

import asyncio

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

import asyncpg  # noqa: E402
from platform_tenancy import tenant_tx  # noqa: E402

from web_backend import acceso  # noqa: E402
from web_backend.tests import test_integracion_acceso as _acceso  # noqa: E402
from web_backend.tests.soporte import CLAVE_HMAC, http  # noqa: E402
from web_backend.tests.test_integracion import _PoolDeUnaConexion  # noqa: E402
from web_backend.tests.test_integracion_acceso import (  # noqa: E402
    EMAIL,
    EMAIL_NORMALIZADO,
    _abrir_sesion,
    _apps_concurrentes,
    _canjear,
    _cookie,
    _equivocado,
    _pedir,
)

# Los escenarios de la prueba de acceso (dos negocios activos y la app con el rol real) sirven tal cual.
escenario = _acceso.escenario
servicio = _acceso.servicio

ATACANTE = "192.0.2.66"
OTRA_IP = "198.51.100.7"
CODIGO_429 = "demasiados_intentos"


async def _fallos(db, tenant) -> int:
    return await db.fetchval("select count(*) from public.fallos_codigo_web where tenant_id = $1", tenant)


async def _fallar(app, slug, codigo, veces, *, ip=ATACANTE, email=EMAIL):
    return [(await _canjear(app, slug, _equivocado(codigo), email=email, ip=ip)).status_code for _ in range(veces)]


async def test_el_fallo_se_guarda_solo_con_los_hashes_del_email_y_de_la_ip(servicio, escenario, db_superuser):
    await _pedir(servicio, escenario["slug_a"])
    codigo = servicio.state.cliente_email.ultimo_codigo()
    assert (await _canjear(servicio, escenario["slug_a"], _equivocado(codigo), ip=ATACANTE)).status_code == 401
    fila = await db_superuser.fetchrow("select * from public.fallos_codigo_web")
    assert fila["tenant_id"] == escenario["a"] and fila["created_at"] is not None
    assert fila["email_hash"] == acceso.hash_email(CLAVE_HMAC, escenario["a"], EMAIL_NORMALIZADO)
    assert fila["ip_hash"] == acceso.hash_ip(CLAVE_HMAC, escenario["a"], ATACANTE)
    assert EMAIL_NORMALIZADO not in repr(dict(fila)) and ATACANTE not in repr(dict(fila))


async def test_tres_fallos_de_una_ip_dan_429_sin_gastar_el_codigo_y_la_duena_canjea_desde_otra_ip(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    await _pedir(servicio, slug)
    codigo = servicio.state.cliente_email.ultimo_codigo()
    assert await _fallar(servicio, slug, codigo, 3) == [401, 401, 401]
    r = await _canjear(servicio, slug, codigo, ip=ATACANTE)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_429
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    assert await db_superuser.fetchval("select intentos from public.codigos_web") == 3
    assert await _fallos(db_superuser, escenario["a"]) == 3  # el 429 no escribe nada
    assert (await _canjear(servicio, slug, codigo, ip=OTRA_IP)).status_code == 200
    assert await _fallos(db_superuser, escenario["a"]) == 3  # el canje correcto tampoco cuenta


async def test_el_retry_after_es_lo_que_falta_para_que_el_fallo_del_tope_salga_de_la_hora(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    await _pedir(servicio, slug)
    codigo = servicio.state.cliente_email.ultimo_codigo()
    await _fallar(servicio, slug, codigo, 3)
    # El código se pidió hace más tiempo que el fallo más viejo: los tres siguen contando sobre él.
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '45 minutes', "
        "expira_at = now() - interval '35 minutes'"
    )
    await db_superuser.execute(
        "update public.fallos_codigo_web set created_at = now() - interval '30 minutes' "
        "where id = (select id from public.fallos_codigo_web order by created_at limit 1)"
    )
    # El tercero más nuevo es el más viejo de los tres: sale de la hora en 30 minutos.
    r = await _canjear(servicio, slug, codigo, ip=ATACANTE)
    assert r.status_code == 429 and abs(int(r.headers["retry-after"]) - 1800) <= 5


async def test_pedir_un_codigo_nuevo_le_devuelve_los_intentos_a_quien_se_equivoco(servicio, escenario):
    slug = escenario["slug_a"]
    await _pedir(servicio, slug)
    await _fallar(servicio, slug, servicio.state.cliente_email.ultimo_codigo(), 3)
    assert (await _canjear(servicio, slug, "123456", ip=ATACANTE)).status_code == 429
    await _pedir(servicio, slug, ip=OTRA_IP)
    nuevo = servicio.state.cliente_email.ultimo_codigo()
    assert (await _canjear(servicio, slug, nuevo, ip=ATACANTE)).status_code == 200


async def test_sin_codigo_pedido_los_fallos_se_cuentan_y_el_429_es_el_mismo(servicio, escenario, db_superuser):
    slug = escenario["slug_a"]
    sin = [(await _canjear(servicio, slug, "123456", ip=ATACANTE)).status_code for _ in range(3)]
    assert sin == [401, 401, 401] and await _fallos(db_superuser, escenario["a"]) == 3
    r_sin = await _canjear(servicio, slug, "123456", ip=ATACANTE)
    await _pedir(servicio, slug, email="ana2@ejemplo.test")
    codigo = servicio.state.cliente_email.ultimo_codigo()
    await _fallar(servicio, slug, codigo, 3, ip=OTRA_IP, email="ana2@ejemplo.test")
    r_con = await _canjear(servicio, slug, codigo, ip=OTRA_IP, email="ana2@ejemplo.test")
    assert r_sin.status_code == r_con.status_code == 429
    assert r_sin.json() == r_con.json() and set(r_sin.headers) == set(r_con.headers)


async def test_el_tope_por_hora_es_de_veinte_sumando_todos_los_emails_e_independiente_del_del_codigo(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    for n in range(20):
        r = await _canjear(servicio, slug, "123456", email=f"p{n}@ejemplo.test", ip=ATACANTE)
        assert r.status_code == 401, n
    r = await _canjear(servicio, slug, "123456", email="otra@ejemplo.test", ip=ATACANTE)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_429
    assert (await _canjear(servicio, slug, "123456", email="otra@ejemplo.test", ip=OTRA_IP)).status_code == 401
    assert (await _canjear(servicio, escenario["slug_b"], "123456", ip=ATACANTE)).status_code == 401  # otro negocio
    assert await _fallos(db_superuser, escenario["a"]) == 21  # los 20 y el de la otra IP


async def test_los_fallos_de_hace_mas_de_una_hora_no_cuentan_y_se_podan_con_el_siguiente(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    await _pedir(servicio, slug)
    codigo = servicio.state.cliente_email.ultimo_codigo()
    await _fallar(servicio, slug, codigo, 3)
    await db_superuser.execute("update public.fallos_codigo_web set created_at = now() - interval '61 minutes'")
    assert (await _canjear(servicio, slug, _equivocado(codigo), ip=ATACANTE)).status_code == 401
    assert await _fallos(db_superuser, escenario["a"]) == 1  # los tres viejos se podaron con el nuevo


async def test_reautenticar_comparte_el_conteo_con_el_ingreso(servicio, escenario, db_superuser):
    slug, tenant = escenario["slug_a"], escenario["a"]
    token = await _abrir_sesion(servicio, slug, tenant)
    await db_superuser.execute("update public.sesiones_web set codigo_verificado_at = now() - interval '1 hour'")
    await _pedir(servicio, slug)
    codigo = servicio.state.cliente_email.ultimo_codigo()
    await _fallar(servicio, slug, codigo, 2)

    async def reautenticar(valor, ip):
        return await http(servicio).post(
            f"/negocios/{slug}/sesion/reautenticar",
            json={"email": EMAIL, "codigo": valor},
            headers={**_cookie(token, tenant), "Origin": "https://agendemos.ar", "CF-Connecting-IP": ip},
        )

    assert (await reautenticar(_equivocado(codigo), ATACANTE)).status_code == 401
    r = await reautenticar(codigo, ATACANTE)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_429 and "retry-after" in r.headers
    assert await db_superuser.fetchval("select intentos from public.codigos_web where usado_at is null") == 3
    assert (await reautenticar(codigo, OTRA_IP)).status_code == 200


async def test_el_rol_de_la_web_no_cambia_ni_borra_fallos_ni_los_escribe_en_otro_negocio(
    servicio, escenario, conectar_como
):
    await _pedir(servicio, escenario["slug_a"])
    await _fallar(servicio, escenario["slug_a"], servicio.state.cliente_email.ultimo_codigo(), 1)
    pool = _PoolDeUnaConexion(await conectar_como("web_reservas"))
    for sql in (
        "update public.fallos_codigo_web set ip_hash = $1",
        "delete from public.fallos_codigo_web",
        "insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at) "
        "select tenant_id, $1, $1, now() - interval '9 days' from public.fallos_codigo_web",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.execute(sql, *(["2" * 64] if "$1" in sql else []))
    with pytest.raises(asyncpg.PostgresError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.execute(
                "insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash) values ($1, $2, $2)",
                escenario["b"],
                "3" * 64,
            )
    async with tenant_tx(pool, escenario["b"]) as tx:
        assert await tx.fetchval("select count(*) from public.fallos_codigo_web") == 0  # RLS: lo de A no se ve


# --- Concurrencia: canjes simultáneos con conexiones reales distintas ------------------------------------------------


async def test_canjes_simultaneos_de_una_ip_sobre_un_codigo_no_superan_el_tope(conectar_como, escenario, db_superuser):
    apps = await _apps_concurrentes(conectar_como, 8)
    assert (await _pedir(apps[0], escenario["slug_a"])).status_code == 202
    codigo = apps[0].state.cliente_email.ultimo_codigo()
    respuestas = await asyncio.gather(
        *[_canjear(app, escenario["slug_a"], _equivocado(codigo), ip=ATACANTE) for app in apps]
    )
    assert sorted(r.status_code for r in respuestas) == [401] * 3 + [429] * 5
    assert await db_superuser.fetchval("select intentos from public.codigos_web") == 3
    assert await _fallos(db_superuser, escenario["a"]) == 3


async def test_canjes_simultaneos_de_una_ip_con_emails_distintos_no_superan_el_tope_por_hora(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 8, limite_fallos_por_ip_hora=3)
    respuestas = await asyncio.gather(
        *[
            _canjear(app, escenario["slug_a"], "123456", email=f"p{n}@ejemplo.test", ip=ATACANTE)
            for n, app in enumerate(apps)
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [401] * 3 + [429] * 5
    assert await _fallos(db_superuser, escenario["a"]) == 3


async def test_canjes_y_pedidos_cruzados_simultaneos_no_se_bloquean_ni_dan_error(conectar_como, escenario):
    """Los locks del canje (por IP) y los del pedido (email y después IP) no se cruzan: terminan sin deadlock."""
    apps = await _apps_concurrentes(conectar_como, 12)
    assert (await _pedir(apps[0], escenario["slug_a"], email="e0@ejemplo.test")).status_code == 202
    codigo = apps[0].state.cliente_email.ultimo_codigo()
    trabajos = []
    for n, app in enumerate(apps):
        ip = f"198.51.100.{n % 3 + 1}"
        if n % 2:
            trabajos.append(_pedir(app, escenario["slug_a"], email=f"e{n % 2}@ejemplo.test", ip=ip))
        else:
            trabajos.append(_canjear(app, escenario["slug_a"], _equivocado(codigo), email="e0@ejemplo.test", ip=ip))
    respuestas = await asyncio.wait_for(asyncio.gather(*trabajos), timeout=60)
    assert {r.status_code for r in respuestas} <= {202, 401, 429}
