"""Fixtures compartidas de los tests de integración contra Postgres (Supabase local).

Los tests marcados `integracion` necesitan `DATABASE_URL` apuntando a una base con las
migraciones aplicadas (local: `supabase start` -> postgresql://postgres:postgres@127.0.0.1:54322/postgres).
Sin `DATABASE_URL` se saltan solos (skip, no fallo).

Las contraseñas de los roles de login no se versionan: al empezar la sesión de tests se
generan al azar (o se toman de `INTEGRACION_ROLES_PASSWORD`, si se quiere fijar una) y se
asignan con `alter role` usando el superusuario de test. Solo sirven para esa base local.
"""

import asyncio
import faulthandler
import os
import secrets
import sys
import zlib
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import pytest

ROLES_LOGIN = (
    "bot_service",
    "dashboard_service",
    "platform_admin",
    "platform_admin_readonly",
    "purge_job",
    "scheduler_job",
    "web_reservas",
    "enviador",
)


# Topes a toda espera de los tests de integración: un candado ajeno o una transacción que quedó abierta tiene que
# terminar en un error con diagnóstico, nunca colgar el job hasta el límite del CI.
# - lock_timeout: la base corta cualquier espera de candado a los 30 s.
# - idle_in_transaction_session_timeout: la base mata la sesión que dejó una transacción abierta y libera sus candados.
# - command_timeout: el cliente corta cualquier comando de estas conexiones a los 240 s (la poda grande llegó a 150 s).
# - tope por test (watchdog): si igual algo se cuelga, el proceso vuelca la traza de todos los hilos y termina.
TOPE_ESPERA_CANDADO = "30s"
TOPE_TRANSACCION_OCIOSA = "60s"
TOPE_COMANDO_SEG = 240
TOPE_TEST_SEG = int(os.environ.get("INTEGRACION_TIMEOUT_TEST", "420"))
_AJUSTES_SERVIDOR = {
    "lock_timeout": TOPE_ESPERA_CANDADO,
    "idle_in_transaction_session_timeout": TOPE_TRANSACCION_OCIOSA,
}


# Solo para que una prueba rota no se cuelgue al esperar un bloqueo: no mide cuánto tarda. Es mayor que
# `TOPE_ESPERA_CANDADO`, así que quien espera termina con su error antes que quien lo observa.
CORTE_SI_SE_CUELGA_SEG = 60


async def _hasta_que_la_base_lo_muestre(db, consulta: str, pid: int, tarea) -> None:
    async def mirar():
        while not await db.fetchval(consulta, pid):  # noqa: ASYNC110 - lo que se mira está en la base
            assert not tarea.done(), f"no hubo espera por un bloqueo: terminó antes ({tarea})"
            await asyncio.sleep(0.02)

    await asyncio.wait_for(mirar(), CORTE_SI_SE_CUELGA_SEG)


@pytest.fixture
def esperar_bloqueada():
    """`await esperar_bloqueada(db, conn, tarea)`: hasta que la base muestre a `conn` esperando un bloqueo. Si `tarea`
    (lo que corre en `conn`) termina antes, no hubo concurrencia. `db` es una conexión sin transacción abierta."""

    async def _esperar(db, conn, tarea) -> None:
        consulta = "select exists(select 1 from pg_stat_activity where pid = $1 and wait_event_type = 'Lock')"
        await _hasta_que_la_base_lo_muestre(db, consulta, conn.get_server_pid(), tarea)

    return _esperar


@pytest.fixture
def esperar_bloqueada_por():
    """`await esperar_bloqueada_por(db, conn, tarea)`: hasta que alguien espere un bloqueo que tiene `conn`, para cuando
    no se sabe qué conexión usa `tarea`. `pg_locks` es en vivo aunque `db` tenga una transacción abierta."""

    async def _esperar(db, conn, tarea) -> None:
        consulta = "select exists(select 1 from pg_locks where not granted and $1 = any(pg_blocking_pids(pid)))"
        await _hasta_que_la_base_lo_muestre(db, consulta, conn.get_server_pid(), tarea)

    return _esperar


async def _conectar_con_topes(dsn: str):
    import asyncpg

    return await asyncpg.connect(dsn, timeout=30, command_timeout=TOPE_COMANDO_SEG, server_settings=_AJUSTES_SERVIDOR)


_STDERR_REAL = None


def pytest_addoption(parser):
    parser.addoption(
        "--parte",
        metavar="I/N",
        help="corre solo la parte I de N, repartida por archivo (la usa .github/scripts/pytest_en_partes.py)",
    )


def parte_del_archivo(ruta: str, partes: int) -> int:
    """De 1 a `partes`. Depende solo de la ruta: cada archivo cae en una y solo una, aunque los ids de sus tests cambien
    de una corrida a otra."""
    return zlib.crc32(ruta.encode()) % partes + 1


def _dejar_solo_la_parte(config, items) -> None:
    pedida = config.getoption("--parte")
    if not pedida:
        return
    parte, partes = (int(x) for x in pedida.split("/"))
    if not 1 <= parte <= partes:
        raise pytest.UsageError(f"--parte {pedida}: tiene que ser I/N con I entre 1 y N")
    propios: list = []
    ajenos: list = []
    for item in items:
        (propios if parte_del_archivo(item.nodeid.split("::")[0], partes) == parte else ajenos).append(item)
    config.hook.pytest_deselected(items=ajenos)
    items[:] = propios


def pytest_configure(config):
    """Guarda una copia del stderr real: la captura de pytest se lo tragaría y la traza del watchdog se perdería."""
    global _STDERR_REAL  # noqa: PLW0603
    archivo_traza = os.environ.get("INTEGRACION_TRAZA_ARCHIVO")
    if archivo_traza:
        # Destino alternativo (lo usa el test del tope): un archivo no pasa por la captura ni por un pipe que se pierda
        # cuando el proceso termina de golpe, así la traza queda siempre disponible para quien la quiera leer.
        _STDERR_REAL = Path(archivo_traza).open("w", encoding="utf-8")  # noqa: SIM115
        return
    try:
        _STDERR_REAL = os.fdopen(os.dup(sys.stderr.fileno()), "w")
    except (AttributeError, OSError, ValueError):
        _STDERR_REAL = None


@pytest.fixture(autouse=True)
def _sondeo_de_salud_sin_cache(monkeypatch):
    """Los tests de `/health` cambian el estado de la base entre pedidos: sin ventana de caché. Los de la caché misma
    la vuelven a poner."""
    try:
        from turnos_http import salud
    except ImportError:  # entorno sin las apps en el pythonpath
        return
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 0.0)


@pytest.fixture(autouse=True)
def _tope_por_test_integracion(request):
    """Watchdog por test de integración (sin dependencias): si un test no termina, vuelca las trazas y corta."""
    if "integracion" not in request.keywords:
        yield
        return
    faulthandler.dump_traceback_later(TOPE_TEST_SEG, exit=True, file=_STDERR_REAL or sys.__stderr__)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def pytest_collection_modifyitems(config, items):
    _dejar_solo_la_parte(config, items)
    if os.environ.get("DATABASE_URL"):
        return
    saltar = pytest.mark.skip(reason="DATABASE_URL no definida: tests de integración omitidos")
    for item in items:
        if "integracion" in item.keywords:
            item.add_marker(saltar)


def _dsn_para_rol(dsn_base: str, rol: str, password: str) -> str:
    partes = urlsplit(dsn_base)
    host = partes.hostname or "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{quote(rol, safe='')}:{quote(password, safe='')}@{host}"
    if partes.port:
        netloc += f":{partes.port}"
    return urlunsplit((partes.scheme, netloc, partes.path, partes.query, ""))


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL no definida")
    return url


@pytest.fixture(scope="session")
def roles_password(database_url: str) -> str:
    """Contraseña efímera de test, asignada a los 8 roles de login al empezar la sesión."""
    password = os.environ.get("INTEGRACION_ROLES_PASSWORD") or secrets.token_urlsafe(24)

    async def _asignar() -> None:
        conn = await _conectar_con_topes(database_url)
        try:
            for rol in ROLES_LOGIN:
                # alter role no admite parámetros: la contraseña se escapa como literal.
                literal = password.replace("'", "''")
                await conn.execute(f"alter role {rol} with password '{literal}'")
        finally:
            await conn.close()

    asyncio.run(_asignar())
    return password


@pytest.fixture
async def db_superuser(database_url: str):
    """Conexión asyncpg como superusuario de test (el de DATABASE_URL)."""
    conn = await _conectar_con_topes(database_url)
    try:
        yield conn
    finally:
        await conn.close()


@pytest.fixture
async def db_superuser_aparte(database_url: str):
    """Segunda conexión de superusuario, independiente de `db_superuser` (para tests con dos sesiones a la vez)."""
    conn = await _conectar_con_topes(database_url)
    try:
        yield conn
    finally:
        await conn.close()


@pytest.fixture
async def conectar_superuser(database_url: str):
    """Fábrica de conexiones de superusuario (con topes) para tests con varias sesiones. Cierra todo al terminar."""
    abiertas: list = []

    async def _conectar():
        conn = await _conectar_con_topes(database_url)
        abiertas.append(conn)
        return conn

    try:
        yield _conectar
    finally:
        for conn in abiertas:
            await conn.close()


@pytest.fixture
async def conectar_dsn():
    """Fábrica `conn = await conectar_dsn(dsn)`: conexión con topes a un DSN cualquiera. Cierra todo al terminar."""
    abiertas: list = []

    async def _conectar(dsn: str):
        conn = await _conectar_con_topes(dsn)
        abiertas.append(conn)
        return conn

    try:
        yield _conectar
    finally:
        for conn in abiertas:
            await conn.close()


@pytest.fixture
async def conectar_como(database_url: str, roles_password: str):
    """Fábrica: `conn = await conectar_como("dashboard_service")`. Cierra todo al terminar."""
    abiertas: list = []

    async def _conectar(rol: str):
        if rol not in ROLES_LOGIN:
            raise ValueError(f"Rol de login desconocido: {rol}")
        conn = await _conectar_con_topes(_dsn_para_rol(database_url, rol, roles_password))
        abiertas.append(conn)
        return conn

    try:
        yield _conectar
    finally:
        for conn in abiertas:
            await conn.close()


@pytest.fixture
async def dsn_servidor_mudo():
    """DSN de un servidor TCP que acepta conexiones y nunca responde (simula una base congelada). Sin DB real."""
    conexiones: list[asyncio.StreamWriter] = []

    async def _acepta_y_calla(_reader, writer):
        conexiones.append(writer)  # se mantiene abierta; no se lee ni se escribe nada

    servidor = await asyncio.start_server(_acepta_y_calla, "127.0.0.1", 0)
    puerto = servidor.sockets[0].getsockname()[1]
    try:
        yield f"postgresql://u:p@127.0.0.1:{puerto}/db"
    finally:
        for w in conexiones:
            w.close()
        servidor.close()


@pytest.fixture(autouse=True)
def _sin_commit_de_la_plataforma(monkeypatch):
    """Los tests de `/health` no dependen del commit del entorno donde corren."""
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
