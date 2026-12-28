"""Carreras de reservas y de códigos contra Postgres real con el rol `web_reservas` y conexiones distintas.

Cada pedido simultáneo sale de su propia conexión (`asyncio.gather` sobre una app por conexión), así que los pedidos
se pisan de verdad en la base: nada simula al segundo pedido. Los topes (por email, por IP, por código) y las
exclusiones (un horario, una clave de idempotencia, un turno que se mueve y se cancela) tienen que aguantar 20 a la vez.

Ningún test duerme para "dar tiempo": la sincronización es la de los locks de la base, y todo está acotado con
`asyncio.wait_for`.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from platform_tenancy import tenant_tx  # noqa: E402

from web_backend import acceso  # noqa: E402
from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _catalogo, _PoolDeUnaConexion  # noqa: E402
from web_backend.tests.test_integracion_acceso import (  # noqa: E402
    _canjear,
    _cookie,
    _encabezados,
    _equivocado,
    _pedir,
    _token,
)
from web_backend.tests.test_integracion_cambios import (  # noqa: E402
    _auditoria,
    _avisos,
    _cancelar,
    _mover,
    _reservar_turno,
)
from web_backend.tests.test_integracion_reservas import (  # noqa: E402
    _apps_concurrentes,
    _contar,
    _inicio,
    _reservar,
    _reservar_con_clave,
    _sesion,
)

# Los escenarios de la prueba de reservas (dos negocios con su catálogo y la app con el rol real) sirven tal cual.
escenario = _res.escenario
servicio = _res.servicio


@pytest.fixture(autouse=True)
async def _sin_fallos_de_codigo_sueltos(escenario, db_superuser):
    """Los canjes rechazados dejan filas en `fallos_codigo_web`, que el borrado del escenario no incluye: sin esto
    quedarían huérfanas y otros tests (que leen esa tabla entera) las verían."""
    try:
        yield
    finally:
        await _borrar(
            db_superuser,
            "delete from public.fallos_codigo_web where tenant_id = any($1::uuid[])",
            [escenario["a"], escenario["b"]],
        )


TOPE_SEG = 90  # una carrera que no termina en este tiempo es un bloqueo, no una carrera lenta
CANTIDAD = 20


def _ip(n: int) -> str:
    """Una IP distinta por pedido (documentación, RFC 5737): los topes por IP no interfieren con lo que se prueba."""
    return f"198.51.100.{n + 1}"


async def _juntos(*trabajos):
    return await asyncio.wait_for(asyncio.gather(*trabajos), timeout=TOPE_SEG)


async def _abrir(app, escenario, email, ip, *, slug=None, tenant=None) -> str:
    slug = slug or escenario["slug_a"]
    assert (await _pedir(app, slug, email=email, ip=ip)).status_code == 202
    r = await _canjear(app, slug, app.state.cliente_email.ultimo_codigo(), email=email, ip=ip)
    assert r.status_code == 200, r.text
    return _token(r, tenant or escenario["a"])


async def _sesiones(apps, escenario, prefijo, *, slug=None, tenant=None) -> list[str]:
    """Una sesión por app, abiertas a la vez, cada una con su email y su IP."""
    return await _juntos(
        *[
            _abrir(app, escenario, f"{prefijo}{n}@ejemplo.test", _ip(n), slug=slug, tenant=tenant)
            for n, app in enumerate(apps)
        ]
    )


# --- Reservas del mismo horario ---


async def test_veinte_reservas_simultaneas_del_mismo_horario_crean_un_solo_turno(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    tokens = await _sesiones(apps, escenario, "carrera")
    respuestas = await _juntos(
        *[
            _reservar(app, escenario, token, ip=_ip(n), nombre=f"Persona {n}", telefono=f"11 5555-01{n:02d}")
            for n, (app, token) in enumerate(zip(apps, tokens, strict=True))
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [201] + [409] * (CANTIDAD - 1)
    assert {r.json()["detail"]["codigo"] for r in respuestas if r.status_code == 409} == {"horario_ocupado"}
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 1
    # Un solo juego de avisos: el de la reserva que ganó.
    avisos = await db_superuser.fetchval(
        "select count(*) from public.notification_outbox where tenant_id = $1", escenario["a"]
    )
    assert avisos == 3


async def test_las_reservas_del_mismo_horario_en_dos_negocios_a_la_vez_no_se_pisan_ni_se_ven(
    conectar_como, escenario, db_superuser
):
    """Aislamiento con el rol real: cada negocio se queda con su turno y no ve ni toca el del otro."""
    apps = await _apps_concurrentes(conectar_como, 2)
    token_a = await _abrir(apps[0], escenario, "ana.aisla@ejemplo.test", _ip(0))
    token_b = await _abrir(
        apps[1], escenario, "beto.aisla@ejemplo.test", _ip(1), slug=escenario["slug_b"], tenant=escenario["b"]
    )
    en_a, en_b = await _juntos(
        _reservar(apps[0], escenario, token_a, ip=_ip(0)),
        _reservar(
            apps[1],
            escenario,
            token_b,
            slug=escenario["slug_b"],
            tenant=escenario["b"],
            ip=_ip(1),
            servicio_id=str(escenario["servicio_b"]),
            profesional_id=str(escenario["profesional_b"]),
        ),
    )
    assert (en_a.status_code, en_b.status_code) == (201, 201)
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "bookings", escenario["b"]) == 1
    # Desde la conexión del negocio A (rol real, sin superusuario) el turno de B no existe ni se puede modificar.
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    async with tenant_tx(pool, escenario["a"]) as tx:
        assert await tx.fetchval("select count(*) from public.bookings") == 1
        assert await tx.fetchval("select count(*) from public.bookings where tenant_id = $1", escenario["b"]) == 0
        assert await tx.fetchval("select count(*) from public.end_customers where tenant_id = $1", escenario["b"]) == 0
        assert (
            await tx.execute("update public.bookings set status = 'cancelled' where id = $1::uuid", en_b.json()["id"])
            == "UPDATE 0"
        )
    assert (
        await db_superuser.fetchval("select status from public.bookings where id = $1::uuid", en_b.json()["id"])
        == "confirmed"
    )


# --- Idempotencia ---


@pytest.mark.parametrize("cantidad", [2, CANTIDAD])
async def test_el_mismo_pedido_con_la_misma_clave_enviado_a_la_vez_crea_un_solo_turno(
    conectar_como, escenario, db_superuser, cantidad
):
    apps = await _apps_concurrentes(conectar_como, cantidad)
    token = await _abrir(apps[0], escenario, "clave.carrera@ejemplo.test", _ip(0))
    clave = "0b5f3a52-7c1e-4d0a-9a41-6e2f8d3c9b17"
    respuestas = await _juntos(*[_reservar_con_clave(app, escenario, token, clave) for app in apps])
    assert [r.status_code for r in respuestas] == [201] * cantidad
    assert len({r.json()["id"] for r in respuestas}) == 1
    assert sum("idempotent-replayed" not in r.headers for r in respuestas) == 1
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 1


# --- Mover y cancelar el mismo turno a la vez ---


async def test_mover_y_cancelar_el_mismo_turno_a_la_vez_termina_siempre_cancelado_y_sin_duplicar_avisos(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 6)
    tokens = await _juntos(
        *[_abrir(apps[2 * n], escenario, f"mc{n}@ejemplo.test", _ip(n)) for n in range(3)],
    )
    horas = [("09:00", "11:00"), ("09:30", "11:30"), ("10:00", "10:30")]
    turnos = [
        await _reservar_turno(
            apps[2 * n], escenario, tokens[n], origen, nombre=f"Persona {n}", telefono=f"11 4444-010{n}"
        )
        for n, (origen, _) in enumerate(horas)
    ]
    trabajos = []
    for n, (turno, (_, destino)) in enumerate(zip(turnos, horas, strict=True)):
        trabajos.append(_mover(apps[2 * n], escenario, tokens[n], turno, destino))
        trabajos.append(_cancelar(apps[2 * n + 1], escenario, tokens[n], turno))
    respuestas = await _juntos(*trabajos)
    movimientos, cancelaciones = respuestas[0::2], respuestas[1::2]
    assert [r.status_code for r in cancelaciones] == [200] * 3
    assert {r.status_code for r in movimientos} <= {200, 409}
    for turno, (origen, destino), movimiento in zip(turnos, horas, movimientos, strict=True):
        fila = await db_superuser.fetchrow(
            "select status, lower(time_range) as inicio from public.bookings where id = $1::uuid", turno
        )
        assert fila["status"] == "cancelled"
        esperado = destino if movimiento.status_code == 200 else origen
        assert fila["inicio"] == _res._hora(_res._proximo_lunes(), esperado)
        cancelaciones_avisadas = [
            a for a in await _avisos(db_superuser, escenario["a"], turno) if a[1].endswith("cancelacion")
        ]
        assert len(cancelaciones_avisadas) == 1
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer")) == 3
    movidos = sum(m.status_code == 200 for m in movimientos)
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_moved_by_customer")) == movidos


# --- Códigos: verificaciones simultáneas ---


async def test_veinte_verificaciones_equivocadas_del_mismo_codigo_no_pasan_de_cinco_intentos(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    email = "codigo.carrera@ejemplo.test"
    assert (await _pedir(apps[0], escenario["slug_a"], email=email, ip=_ip(0))).status_code == 202
    codigo = apps[0].state.cliente_email.ultimo_codigo()
    respuestas = await _juntos(
        *[_canjear(app, escenario["slug_a"], _equivocado(codigo), email=email, ip=_ip(n)) for n, app in enumerate(apps)]
    )
    assert {r.status_code for r in respuestas} == {401}
    assert (
        await db_superuser.fetchval("select intentos from public.codigos_web where tenant_id = $1", escenario["a"])
        == acceso.MAX_INTENTOS
    )
    gastados = await _auditoria(db_superuser, escenario["a"], acceso.AUDIT_CODIGO_FALLIDO)
    assert len(gastados) == acceso.MAX_INTENTOS
    # El código quedó agotado: ni el correcto entra, y no se abrió ninguna sesión.
    assert (await _canjear(apps[0], escenario["slug_a"], codigo, email=email, ip=_ip(CANTIDAD))).status_code == 401
    assert await _contar(db_superuser, "sesiones_web", escenario["a"]) == 0


async def test_veinte_verificaciones_correctas_del_mismo_codigo_abren_una_sola_sesion(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    email = "uso.unico@ejemplo.test"
    assert (await _pedir(apps[0], escenario["slug_a"], email=email, ip=_ip(0))).status_code == 202
    codigo = apps[0].state.cliente_email.ultimo_codigo()
    respuestas = await _juntos(
        *[_canjear(app, escenario["slug_a"], codigo, email=email, ip=_ip(n)) for n, app in enumerate(apps)]
    )
    assert sorted(r.status_code for r in respuestas) == [200] + [401] * (CANTIDAD - 1)
    assert await _contar(db_superuser, "sesiones_web", escenario["a"]) == 1
    assert await _contar(db_superuser, "end_customers", escenario["a"]) == 1
    assert len(await _auditoria(db_superuser, escenario["a"], acceso.AUDIT_CODIGO_USADO)) == 1


# --- Códigos: pedidos simultáneos ---


async def test_veinte_pedidos_simultaneos_del_mismo_email_no_pasan_el_tope_por_email(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    respuestas = await _juntos(
        *[_pedir(app, escenario["slug_a"], email="tope.email@ejemplo.test", ip=_ip(n)) for n, app in enumerate(apps)]
    )
    tope = 5  # LIMITE_CODIGOS_EMAIL_DEFECTO
    assert sorted(r.status_code for r in respuestas) == [202] * tope + [429] * (CANTIDAD - tope)
    assert all(int(r.headers["retry-after"]) >= 1 for r in respuestas if r.status_code == 429)
    assert await _contar(db_superuser, "codigos_web", escenario["a"]) == tope
    assert await db_superuser.fetchval("select count(*) from public.pedidos_codigo_web_global") == tope


async def test_pedidos_simultaneos_con_alias_distintos_del_mismo_buzon_suman_en_un_solo_tope(
    conectar_como, escenario, db_superuser
):
    """`juan+1@gmail.com` y `j.u.a.n@gmail.com` son un mismo buzón: a la vez y desde IPs distintas, cuentan juntos."""
    variantes = ["juan+1@gmail.com", "j.u.a.n@gmail.com", "JUAN@googlemail.com", "ju.an+x@gmail.com", "juan@gmail.com"]
    apps = await _apps_concurrentes(conectar_como, CANTIDAD, limite_codigos_por_email=3)
    respuestas = await _juntos(
        *[
            _pedir(app, escenario["slug_a"], email=variantes[n % len(variantes)], ip=_ip(n))
            for n, app in enumerate(apps)
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [202] * 3 + [429] * (CANTIDAD - 3)
    assert await _contar(db_superuser, "codigos_web", escenario["a"]) == 3
    assert await db_superuser.fetchval("select count(distinct alias_hash) from public.codigos_web") == 1
    assert await db_superuser.fetchval("select count(*) from public.pedidos_codigo_web_global") == 3


async def test_veintiun_pedidos_simultaneos_de_una_ip_con_emails_distintos_dejan_pasar_exactamente_veinte(
    conectar_como, escenario, db_superuser
):
    """El borde del tope por IP (20 por hora): el pedido 21 es el único rechazado, sin importar el orden de llegada."""
    apps = await _apps_concurrentes(conectar_como, CANTIDAD + 1)
    respuestas = await _juntos(
        *[
            _pedir(app, escenario["slug_a"], email=f"borde{n}@ejemplo.test", ip="203.0.113.77")
            for n, app in enumerate(apps)
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [202] * CANTIDAD + [429]
    assert await _contar(db_superuser, "codigos_web", escenario["a"]) == CANTIDAD


# --- Entradas inválidas: siempre un error de dominio con su código, nunca un 500 ---


async def test_las_entradas_invalidas_dan_un_error_de_dominio_con_su_codigo_nunca_un_500(servicio, escenario):
    slug = escenario["slug_a"]
    token = await _abrir(servicio, escenario, "invalidas@ejemplo.test", _ip(0))
    cookie = _cookie(token, escenario["a"])
    cuerpo_reserva = _res._cuerpo(escenario)
    pedidos = [
        ("email vacío", "post", f"/negocios/{slug}/codigos", {"email": "", "turnstile_token": "t"}, {}),
        ("email sin arroba", "post", f"/negocios/{slug}/codigos", {"email": "sin-arroba", "turnstile_token": "t"}, {}),
        (
            "email gigante",
            "post",
            f"/negocios/{slug}/codigos",
            {"email": "a" * 400 + "@x.com", "turnstile_token": "t"},
            {},
        ),
        ("email no ascii", "post", f"/negocios/{slug}/codigos", {"email": "ñandú@x.com", "turnstile_token": "t"}, {}),
        ("sin cuerpo", "post", f"/negocios/{slug}/codigos", None, {}),
        ("código sin forma", "post", f"/negocios/{slug}/sesion", {"email": "a@x.com", "codigo": "abc"}, {}),
        ("código enorme", "post", f"/negocios/{slug}/sesion", {"email": "a@x.com", "codigo": "1" * 5000}, {}),
        (
            "negocio inexistente",
            "post",
            "/negocios/no-existe-jamas/codigos",
            {"email": "a@x.com", "turnstile_token": "t"},
            {},
        ),
        (
            "inicio sin zona",
            "post",
            f"/negocios/{slug}/reservas",
            {**cuerpo_reserva, "inicio": "2031-01-01T10:00:00"},
            cookie,
        ),
        ("inicio basura", "post", f"/negocios/{slug}/reservas", {**cuerpo_reserva, "inicio": "ayer"}, cookie),
        (
            "inicio en el pasado",
            "post",
            f"/negocios/{slug}/reservas",
            {**cuerpo_reserva, "inicio": "2020-01-01T10:00:00-03:00"},
            cookie,
        ),
        (
            "servicio no uuid",
            "post",
            f"/negocios/{slug}/reservas",
            {**cuerpo_reserva, "servicio_id": "no-es-uuid"},
            cookie,
        ),
        ("teléfono basura", "post", f"/negocios/{slug}/reservas", {**cuerpo_reserva, "telefono": "abc"}, cookie),
        (
            "clave de idempotencia inválida",
            "post",
            f"/negocios/{slug}/reservas",
            cuerpo_reserva,
            {**cookie, "Idempotency-Key": "x"},
        ),
        ("cancelar un id que no es uuid", "post", f"/negocios/{slug}/reservas/no-es-uuid/cancelar", None, cookie),
        ("mover sin cuerpo", "post", f"/negocios/{slug}/reservas/{uuid.uuid4()}/mover", None, cookie),
    ]
    for nombre, metodo, ruta, cuerpo, encabezados in pedidos:
        r = await http(servicio).request(
            metodo.upper(), ruta, json=cuerpo, headers={**_encabezados(_ip(1)), **encabezados}
        )
        assert 400 <= r.status_code < 500, f"{nombre}: {r.status_code} {r.text}"
        assert isinstance(r.json()["detail"]["codigo"], str), f"{nombre}: {r.text}"


async def test_pedir_dos_veces_el_mismo_horario_en_secuencia_es_un_409_de_dominio_y_no_deja_nada(
    servicio, escenario, db_superuser
):
    """Borde: el segundo pedido del mismo horario (sin carrera) es un 409 de dominio y no deja nada."""
    token = await _abrir(servicio, escenario, "secuencia@ejemplo.test", _ip(0))
    assert (await _reservar(servicio, escenario, token, ip=_ip(0), inicio=_inicio("10:00"))).status_code == 201
    r = await _reservar(servicio, escenario, token, ip=_ip(0), inicio=_inicio("10:00"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] in ("horario_ocupado", "tope_de_turnos_activos")
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


async def test_dos_turnos_del_mismo_cliente_con_profesionales_distintos_movidos_a_la_vez_pasan_de_a_uno_en_el_tope(
    conectar_como, escenario, db_superuser
):
    await db_superuser.execute(
        "update public.tenants set settings = settings || "
        '\'{"booking_max_per_hour": 50, "booking_max_active_per_customer": 50}\'::jsonb where id = $1',
        escenario["a"],
    )
    servicio_2, profesional_2 = await _catalogo(db_superuser, escenario["a"], servicio="Barba", profesional="Beto")
    apps = await _apps_concurrentes(conectar_como, 2)
    token = await _sesion(apps[0], escenario)
    turno_a = await _reservar_turno(apps[0], escenario, token, "09:00")
    turno_c = await _reservar_turno(apps[0], escenario, token, "09:30")
    turno_d = await _reservar_turno(apps[0], escenario, token, "10:00")
    turno_b = await _reservar_turno(
        apps[0], escenario, token, "09:00", servicio_id=str(servicio_2), profesional_id=str(profesional_2)
    )
    # El cliente lleva 9 movimientos repartidos (ningún turno llega a su propio tope de 3)
    for turno, hechos in ((turno_a, 2), (turno_b, 2), (turno_c, 3), (turno_d, 2)):
        await db_superuser.execute(
            "update public.bookings set movimientos_cliente = $2 where id = $1::uuid", turno, hechos
        )
    avisos = len(await _avisos(db_superuser, escenario["a"], turno_a)) + len(
        await _avisos(db_superuser, escenario["a"], turno_b)
    )
    respuestas = await asyncio.gather(
        _mover(apps[0], escenario, token, turno_a, "11:00"), _mover(apps[1], escenario, token, turno_b, "11:00")
    )
    assert sorted(r.status_code for r in respuestas) == [200, 409]
    rechazada = next(r for r in respuestas if r.status_code == 409)
    assert rechazada.json()["detail"]["codigo"] == "demasiados_cambios"
    total = await db_superuser.fetchval(
        "select sum(movimientos_cliente) from public.bookings where tenant_id = $1", escenario["a"]
    )
    assert total == 10
    nuevos = len(await _avisos(db_superuser, escenario["a"], turno_a)) + len(
        await _avisos(db_superuser, escenario["a"], turno_b)
    )
    assert nuevos == avisos + 3  # el movimiento que pasó (aviso al cliente, al negocio y Calendar); el otro, ninguno
