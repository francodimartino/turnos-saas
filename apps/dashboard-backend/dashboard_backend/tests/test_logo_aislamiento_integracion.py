"""Logo del local contra Postgres real como `dashboard_service` (RLS, grants y triggers de la base) y un Storage
simulado que conserva los objetos, con dos negocios: el nombre del objeto lo genera el servidor, ningún negocio sube
con el nombre de otro ni borra ni apunta al logo de otro, y ningún caso raro termina en 500."""

import asyncio
import io
import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from PIL import Image
from turnos_almacenamiento import ClienteAlmacenamiento

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_almacenamiento.testing import imagen_jpg, imagen_png, imagen_webp  # noqa: E402

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, token  # noqa: E402

PNG = imagen_png()
JPG = imagen_jpg()
WEBP = imagen_webp()
MEGA = 1024 * 1024
UNA_HORA = 3600
CLAVE_STORAGE = "clave-de-servicio-ultra-secreta"


class _PoolDeVarias:
    """Pool mínimo con conexiones reales distintas: lo que hace falta para pedidos realmente simultáneos."""

    def __init__(self, conns):
        self._libres: asyncio.Queue = asyncio.Queue()
        for c in conns:
            self._libres.put_nowait(c)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


class _Storage:
    """Storage que conserva los objetos (como la API REST de Supabase) y registra cada pedido."""

    def __init__(self):
        self.objetos: dict[str, float] = {}  # ruta -> momento de creación
        self.pedidos: list[httpx.Request] = []
        self.falla: int | None = None  # si se fija, todo pedido responde con ese estado

    def sembrar(self, ruta, edad_seg=UNA_HORA):
        self.objetos[ruta] = time.time() - edad_seg

    def de(self, tenant):
        return sorted(r for r in self.objetos if r.startswith(f"{tenant}/"))

    async def atender(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        if self.falla is not None:
            return httpx.Response(self.falla, json={"message": f"detalle interno {CLAVE_STORAGE}"})
        partes = req.url.path.removeprefix("/storage/v1/object/")
        if req.method == "POST" and partes.startswith("list/logos"):
            prefijo = json.loads(req.content)["prefix"] + "/"
            return httpx.Response(
                200,
                json=[
                    {
                        "name": r.removeprefix(prefijo),
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t)),
                    }
                    for r, t in self.objetos.items()
                    if r.startswith(prefijo)
                ],
            )
        if req.method == "POST":
            self.objetos[partes.removeprefix("logos/")] = time.time()
            return httpx.Response(200, json={"Key": "x"})
        if req.method == "DELETE":
            for ruta in json.loads(req.content)["prefixes"]:
                self.objetos.pop(ruta, None)
            return httpx.Response(200, json=[])
        return httpx.Response(404)


async def _borrar(conn, sql, *args):
    """DELETE de limpieza sin triggers ni FKs (las invariantes de último owner las frenarían)."""
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios activos, cada uno con su owner."""
    sufijo = uuid.uuid4().hex[:8]
    tenants = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    usuarios = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    for n, t in tenants.items():
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-logo-{n}-{sufijo}"
        )
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", usuarios[n], f"{usuarios[n].hex[:12]}@prueba.invalid"
        )
        await db_superuser.execute(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values ($1, $2, true)",
            t,
            usuarios[n],
        )
    try:
        yield {"tenant": tenants, "usuario": usuarios}
    finally:
        ids = list(tenants.values())
        await _borrar(db_superuser, "delete from public.audit_log where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


@pytest.fixture
def storage():
    return _Storage()


@pytest.fixture
async def app(conectar_como, storage):
    conns = [await conectar_como("dashboard_service") for _ in range(2)]
    assert [await c.fetchval("select session_user") for c in conns] == ["dashboard_service"] * 2
    cliente = ClienteAlmacenamiento(
        "https://proy.supabase.co",
        CLAVE_STORAGE,
        timeout=10.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(storage.atender)),
    )
    app, _, _ = app_de_prueba(pool=_PoolDeVarias(conns), almacenamiento=cliente)
    return app


class _Cliente:
    def __init__(self, app, escenario, negocio):
        self._http = http(app)
        self.tenant = escenario["tenant"][negocio]
        self._headers = {
            "Origin": ORIGEN,
            "Cookie": "dash_acceso="
            + token(user_id=escenario["usuario"][negocio], tenant_id=self.tenant, is_owner=True, aal="aal2"),
        }

    async def __call__(self, metodo, ruta, *, contenido=None, cuerpo=None, headers=None):
        return await self._http.request(
            metodo, ruta, content=contenido, json=cuerpo, headers={**self._headers, **(headers or {})}
        )


@pytest.fixture
def a(app, escenario):
    return _Cliente(app, escenario, "a")


@pytest.fixture
def b(app, escenario):
    return _Cliente(app, escenario, "b")


def _patron(tenant, ext):
    return re.compile(rf"{tenant}/logo-[0-9a-f]{{32}}\.{ext}\Z")


async def _logo_ruta(db, tenant):
    return await db.fetchval("select settings ->> 'logo_ruta' from public.tenants where id = $1", tenant)


async def test_cada_negocio_sube_su_logo_a_su_carpeta_con_un_nombre_generado_por_el_servidor(
    a, b, storage, db_superuser
):
    ra, rb = await a("POST", "/local/logo", contenido=PNG), await b("POST", "/local/logo", contenido=JPG)

    assert ra.status_code == 200 and rb.status_code == 200, (ra.text, rb.text)
    ruta_a, ruta_b = await _logo_ruta(db_superuser, a.tenant), await _logo_ruta(db_superuser, b.tenant)
    assert _patron(a.tenant, "png").match(ruta_a) and _patron(b.tenant, "jpg").match(ruta_b)
    assert storage.de(a.tenant) == [ruta_a] and storage.de(b.tenant) == [ruta_b]
    assert (await a("GET", "/local/settings")).json()["logo_url"].endswith(f"/{ruta_a}")
    assert (await b("GET", "/local/settings")).json()["logo_url"].endswith(f"/{ruta_b}")


@pytest.mark.parametrize(
    "extra",
    [
        {"headers": {"Content-Disposition": 'attachment; filename="../../../etc/passwd"'}},
        {"headers": {"Content-Disposition": "attachment; filename*=UTF-8''..%2F..%2Flogo-x.png"}},
        {"headers": {"X-Filename": "..\\..\\windows\\system32.png", "X-File-Name": "logo-" + "a" * 32 + ".png"}},
        {"headers": {"Content-Type": "image/png; name=../otro.png"}},
        {"headers": {"Content-Type": "image/svg+xml"}},
        {"query": "?nombre=../../logo.png&filename=%2e%2e%2f%2e%2e%2fx&ruta=/etc/passwd&path=C:\\x"},
        {"query": "?nombre=%00logo.png%0d%0aX-Evil:1"},
        {"query": "?nombre=" + "ñ" * 300},
    ],
    ids=lambda e: next(iter(e)),
)
async def test_nombres_raros_o_traversal_en_la_subida_no_cambian_el_nombre_ni_dan_500(
    extra, a, b, storage, db_superuser
):
    r = await a("POST", "/local/logo" + extra.get("query", ""), contenido=PNG, headers=extra.get("headers"))

    assert r.status_code == 200, r.text
    ruta = await _logo_ruta(db_superuser, a.tenant)
    assert _patron(a.tenant, "png").match(ruta)
    assert storage.de(a.tenant) == [ruta] and storage.de(b.tenant) == []
    assert all(".." not in str(p.url) and "passwd" not in str(p.url) for p in storage.pedidos)


async def test_el_negocio_sale_de_la_sesion_aunque_el_pedido_nombre_a_otro(a, b, storage, db_superuser):
    r = await a(
        "POST",
        f"/local/logo?tenant_id={b.tenant}",
        contenido=PNG,
        headers={"X-Tenant-Id": str(b.tenant)},
    )

    assert r.status_code == 200, r.text
    assert await _logo_ruta(db_superuser, b.tenant) is None
    assert storage.de(b.tenant) == [] and len(storage.de(a.tenant)) == 1


@pytest.mark.parametrize("cuerpo", [b"", b"\x00", b"GIF89a" + b"\x00" * 32, b'<svg xmlns="x"/>', PNG[:7], b"RIFF"])
async def test_un_cuerpo_que_no_es_png_jpg_o_webp_da_422_sin_tocar_storage_ni_la_base(cuerpo, a, storage, db_superuser):
    r = await a("POST", "/local/logo", contenido=cuerpo)

    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "logo_tipo_invalido", r.text
    assert storage.pedidos == [] and await _logo_ruta(db_superuser, a.tenant) is None


async def test_casi_1_mb_se_acepta_y_mas_de_1_mb_da_413_sin_dejar_nada_da_413_sin_dejar_nada(a, storage, db_superuser):
    ruido = Image.frombytes("RGB", (500, 500), os.urandom(500 * 500 * 3))  # no comprime: ~750 KB, casi 1 MB
    casi_un_mega = io.BytesIO()
    ruido.save(casi_un_mega, format="PNG")
    assert 700_000 < len(casi_un_mega.getvalue()) < MEGA
    ok = await a("POST", "/local/logo", contenido=casi_un_mega.getvalue())
    assert ok.status_code == 200, ok.text
    guardada = await _logo_ruta(db_superuser, a.tenant)

    largo = await a("POST", "/local/logo", contenido=PNG + b"\x00" * (MEGA - len(PNG) + 1))

    assert largo.status_code == 413
    assert await _logo_ruta(db_superuser, a.tenant) == guardada and storage.de(a.tenant) == [guardada]


@pytest.mark.parametrize(
    "ruta_ajena",
    [
        "{b}/logo-" + "a" * 32 + ".png",
        "../{b}/logo-" + "a" * 32 + ".png",
        "{a}/../{b}/logo-" + "a" * 32 + ".png",
        "/etc/passwd",
        "C:\\Windows\\logo.png",
        "{b}",
        "",
    ],
)
async def test_un_negocio_no_puede_apuntar_su_logo_a_la_ruta_de_otro_por_settings_y_no_da_500(
    ruta_ajena, a, b, db_superuser
):
    texto = ruta_ajena.format(a=a.tenant, b=b.tenant)

    r = await a("PATCH", "/local/settings", cuerpo={"settings": {"logo_ruta": texto}})

    assert r.status_code == 422, r.text
    assert await _logo_ruta(db_superuser, a.tenant) is None and await _logo_ruta(db_superuser, b.tenant) is None


async def test_borrar_el_logo_de_un_negocio_no_toca_el_del_otro_ni_su_ruta(a, b, storage, db_superuser):
    await a("POST", "/local/logo", contenido=PNG)
    await b("POST", "/local/logo", contenido=WEBP)
    ruta_b = await _logo_ruta(db_superuser, b.tenant)

    r = await a("DELETE", "/local/logo")

    assert r.status_code == 200, r.text
    assert await _logo_ruta(db_superuser, a.tenant) is None and storage.de(a.tenant) == []
    assert await _logo_ruta(db_superuser, b.tenant) == ruta_b and storage.de(b.tenant) == [ruta_b]
    assert (await a("DELETE", "/local/logo")).status_code == 200  # idempotente
    assert storage.de(b.tenant) == [ruta_b]


async def test_la_limpieza_de_un_negocio_no_borra_objetos_viejos_del_otro(a, b, storage, db_superuser):
    viejo_a = f"{a.tenant}/logo-{'1' * 32}.png"
    viejo_b = f"{b.tenant}/logo-{'2' * 32}.png"
    storage.sembrar(viejo_a)
    storage.sembrar(viejo_b)

    r = await a("POST", "/local/logo", contenido=PNG)

    assert r.status_code == 200, r.text
    assert viejo_a not in storage.objetos  # lo viejo del propio negocio que no es el vigente sí se barre
    assert storage.de(b.tenant) == [viejo_b] and await _logo_ruta(db_superuser, b.tenant) is None


async def test_dos_negocios_suben_a_la_vez_y_cada_uno_queda_con_su_logo_vigente_en_su_carpeta(
    a, b, storage, db_superuser
):
    respuestas = await asyncio.gather(a("POST", "/local/logo", contenido=PNG), b("POST", "/local/logo", contenido=JPG))

    assert [r.status_code for r in respuestas] == [200, 200]
    ruta_a, ruta_b = await _logo_ruta(db_superuser, a.tenant), await _logo_ruta(db_superuser, b.tenant)
    assert _patron(a.tenant, "png").match(ruta_a) and _patron(b.tenant, "jpg").match(ruta_b)
    assert storage.de(a.tenant) == [ruta_a] and storage.de(b.tenant) == [ruta_b]


async def test_dos_subidas_simultaneas_del_mismo_negocio_dejan_una_ruta_que_existe_en_storage(
    a, b, storage, db_superuser
):
    respuestas = await asyncio.gather(a("POST", "/local/logo", contenido=PNG), a("POST", "/local/logo", contenido=JPG))

    assert [r.status_code for r in respuestas] == [200, 200]
    ruta = await _logo_ruta(db_superuser, a.tenant)
    assert _patron(a.tenant, "(png|jpg)").match(ruta) and ruta in storage.objetos
    assert storage.de(b.tenant) == [] and await _logo_ruta(db_superuser, b.tenant) is None


@pytest.mark.parametrize("estado", [500, 502, 503, 429])
async def test_con_storage_caido_responde_503_sin_500_ni_detalle_del_proveedor_y_sin_cambiar_la_base(
    estado, a, storage, db_superuser
):
    storage.falla = estado

    r = await a("POST", "/local/logo", contenido=PNG)

    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "almacenamiento_no_disponible", r.text
    assert CLAVE_STORAGE not in r.text and await _logo_ruta(db_superuser, a.tenant) is None


async def test_si_storage_cae_despues_de_guardar_el_borrado_igual_quita_la_ruta_sin_500(a, storage, db_superuser):
    assert (await a("POST", "/local/logo", contenido=PNG)).status_code == 200
    storage.falla = 500

    r = await a("DELETE", "/local/logo")

    assert r.status_code == 200, r.text
    assert await _logo_ruta(db_superuser, a.tenant) is None


async def test_cada_cambio_de_logo_queda_en_el_audit_log_de_su_negocio_y_no_del_otro(a, b, db_superuser):
    await a("POST", "/local/logo", contenido=PNG)
    await a("DELETE", "/local/logo")

    def acciones(tenant):
        return db_superuser.fetch(
            "select action, actor_type, tenant_id from public.audit_log where tenant_id = $1 order by created_at",
            tenant,
        )

    filas_a, filas_b = await acciones(a.tenant), await acciones(b.tenant)
    assert [f["action"] for f in filas_a] == ["settings_updated", "settings_updated"]
    assert {(f["actor_type"], f["tenant_id"]) for f in filas_a} == {("staff", a.tenant)}
    assert filas_b == []
