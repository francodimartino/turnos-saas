"""Job de vencimiento con una base simulada: solo vence y encola, no reclama ni envía nada; sin Postgres.

Las filas simuladas tienen las columnas que devuelven las funciones reales (`tenant_id`, `booking_id`, `outbox_id`);
lo que depende de SQL (a quién se le encola, con qué canal y cuándo) se prueba en `test_integracion.py` y en pgTAP.
"""

import ast
import json
import logging
import pathlib
import re
import uuid
from contextlib import asynccontextmanager

import pytest

from jobs_vencimiento import Resultado, ejecutar, ejecutar_unico

SQL_NEGOCIOS = "select tenant_id from public.tenants_con_vencimientos()"
SQL_VENCER = "select * from public.expire_pending_bookings($1)"
SQL_CAMBIOS = "select * from public.revert_expired_booking_changes($1)"
SQL_PODA_SESIONES = "select public.prune_bot_sessions()"
SQL_PODA_OUTBOX = "select public.prune_notification_outbox($1)"
SQL_PODA_WEB = "select codigos, reservas_ip, fallos, claves, cambios_email from public.podar_datos_web_vencidos()"
SQL_PODA_ESPERA = "select pedidos, avisos from public.podar_lista_espera_vencida()"
SQL_PODA_ENLACES = "select enlaces, confirmaciones from public.podar_enlaces_turno_vencidos()"
SQL_PODA_ENVIOS = "select public.podar_envios_manuales_vencidos()"
SQL_PODA_GLOBAL = "select public.podar_pedidos_codigo_web_global()"
MOTIVO_PII = "5491155550001"  # un dato del cliente que jamás tiene que aparecer en un reporte ni en un log


class ConexionFalsa:
    def __init__(self, base):
        self.base = base

    async def fetch(self, sql, *args):
        self.base.sentencias.append((sql, args))
        if sql in self.base.fallan or (sql, args[0] if args else None) in self.base.fallan_negocio:
            raise RuntimeError(f"roto con {MOTIVO_PII}")
        if sql == SQL_NEGOCIOS:
            return [{"tenant_id": t} for t in self.base.negocios]
        if sql == SQL_VENCER:
            return [f for f in self.base.vencidos if f["tenant_id"] == args[0]]
        if sql == SQL_CAMBIOS:
            return [f for f in self.base.cambios if f["tenant_id"] == args[0]]
        raise AssertionError(f"el job no puede ejecutar: {sql}")

    async def fetchrow(self, sql, *args):
        self.base.sentencias.append((sql, args))
        if sql in self.base.fallan:
            raise RuntimeError(f"roto con {MOTIVO_PII}")
        if sql == SQL_PODA_WEB:
            return self.base.web
        if sql == SQL_PODA_ESPERA:
            return self.base.espera
        if sql == SQL_PODA_ENLACES:
            return self.base.enlaces
        raise AssertionError(f"el job no puede ejecutar: {sql}")

    async def fetchval(self, sql, *args):
        self.base.sentencias.append((sql, args))
        if sql in self.base.fallan:
            raise RuntimeError(f"roto con {MOTIVO_PII}")
        if sql == SQL_PODA_SESIONES:
            return self.base.sesiones
        if sql == SQL_PODA_OUTBOX:
            return self.base.podadas
        if sql == SQL_PODA_ENVIOS:
            return self.base.envios
        if sql == SQL_PODA_GLOBAL:
            return self.base.pedidos_globales
        raise AssertionError(f"el job no puede ejecutar: {sql}")

    async def execute(self, sql, *args):
        raise AssertionError(f"el job no ejecuta sentencias propias: {sql}")


class BaseFalsa:
    def __init__(
        self,
        vencidos=(),
        cambios=(),
        sesiones=3,
        podadas=7,
        fallan=(),
        fallan_negocio=(),
        web=None,
        espera=None,
        enlaces=None,
        envios=14,
        pedidos_globales=15,
    ):
        self.envios = envios
        self.pedidos_globales = pedidos_globales
        self.enlaces = {"enlaces": 12, "confirmaciones": 13} if enlaces is None else enlaces
        self.espera = {"pedidos": 10, "avisos": 11} if espera is None else espera
        self.web = (
            {"codigos": 4, "reservas_ip": 5, "fallos": 6, "claves": 8, "cambios_email": 9} if web is None else web
        )
        self.vencidos = list(vencidos)
        self.cambios = list(cambios)
        self.sesiones = sesiones
        self.podadas = podadas
        self.fallan = set(fallan)  # sentencias que fallan para todos los negocios
        self.fallan_negocio = set(fallan_negocio)  # (sentencia, negocio) que fallan solo para ese negocio
        self.sentencias: list[tuple[str, tuple]] = []

    @property
    def negocios(self):
        return list(dict.fromkeys(f["tenant_id"] for f in [*self.vencidos, *self.cambios]))

    @asynccontextmanager
    async def acquire(self):
        yield ConexionFalsa(self)

    @property
    def sqls(self):
        return [s for s, _ in self.sentencias]


def fila(tenant, con_aviso=True):
    return {"tenant_id": tenant, "booking_id": uuid.uuid4(), "outbox_id": uuid.uuid4() if con_aviso else None}


class Reportes:
    def __init__(self):
        self.items = []

    def __call__(self, descripcion, **etiquetas):
        self.items.append((descripcion, etiquetas))


async def test_vence_cuenta_los_avisos_encolados_y_poda():
    t1, t2 = uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(t1), fila(t2), fila(t2, con_aviso=False)], cambios=[fila(t1), fila(t1, False)])
    reportes = Reportes()
    r = await ejecutar(base, reportar=reportes)
    assert (r.vencidos, r.avisos_encolados, r.sin_aviso) == (3, 2, 1)
    assert (r.cambios_vencidos, r.cambios_avisos_encolados, r.cambios_sin_aviso) == (2, 1, 1)
    assert (r.sesiones_borradas, r.outbox_podadas, r.fallos, r.exit_code) == (3, 7, 0, 0)
    assert reportes.items == []


async def test_el_job_solo_ejecuta_las_funciones_de_vencimiento_por_negocio_y_la_poda_en_ese_orden():
    t = uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(t)], cambios=[fila(t)])
    await ejecutar(base, retencion_outbox_dias=45)
    podas = [SQL_PODA_SESIONES, SQL_PODA_OUTBOX, SQL_PODA_WEB, SQL_PODA_ESPERA, SQL_PODA_ENLACES, SQL_PODA_ENVIOS]
    podas.append(SQL_PODA_GLOBAL)
    assert base.sqls == [SQL_NEGOCIOS, SQL_VENCER, SQL_CAMBIOS, *podas]
    assert base.sentencias[-6][1] == (45,)


async def test_el_job_no_reclama_ni_resuelve_ni_envia_el_outbox():
    base = BaseFalsa(vencidos=[fila(uuid.uuid4()) for _ in range(5)], cambios=[fila(uuid.uuid4())])
    await ejecutar(base)
    texto = " ".join(base.sqls)
    for funcion in (
        "claim_notification_outbox",
        "resolve_outbox_delivery",
        "complete_notification_outbox",
        "record_notification_attempt",
        "find_integration",
        "get_integration_secret",
        "registrar_entrega_outbox",
    ):
        assert funcion not in texto, funcion


async def test_cada_negocio_se_vence_con_su_propia_llamada_y_un_solo_tenant_a_la_vez():
    a, b = uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(a), fila(b)], cambios=[fila(b)])
    r = await ejecutar(base)
    assert (r.vencidos, r.avisos_encolados, r.cambios_vencidos) == (3, 3, 1)
    llamadas = [(sql, args) for sql, args in base.sentencias if sql in {SQL_VENCER, SQL_CAMBIOS}]
    assert llamadas == [(SQL_VENCER, (a,)), (SQL_CAMBIOS, (a,)), (SQL_VENCER, (b,)), (SQL_CAMBIOS, (b,))]


async def test_un_negocio_que_falla_se_reporta_con_su_tenant_y_los_demas_vencen_igual(caplog):
    a, b = uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(b), fila(b)], cambios=[fila(a)], fallan_negocio={(SQL_VENCER, a)})
    reportes = Reportes()
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        r = await ejecutar(base, reportar=reportes)
    assert (r.vencidos, r.cambios_vencidos, r.fallos, r.exit_code) == (2, 1, 1, 1)  # b venció; a revirtió su cambio
    assert reportes.items == [("no se pudo vencer turnos", {"motivo": "RuntimeError", "tenant_id": str(a)})]
    (x,) = [x for x in caplog.records if x.getMessage() == "vencimiento_fallo"]
    assert (x.tenant_id, x.motivo, x.descripcion) == (str(a), "RuntimeError", "no se pudo vencer turnos")
    assert MOTIVO_PII not in caplog.text + json.dumps(reportes.items)
    assert _eventos_por_negocio(caplog)[str(b)]["vencidos"] == 2


async def test_si_fallan_todos_los_negocios_cada_uno_se_intenta_y_se_cuenta_su_fallo():
    a, b = uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(b)], fallan={SQL_VENCER})
    reportes = Reportes()
    r = await ejecutar(base, reportar=reportes)
    assert r.fallos == 2 and sorted(e["tenant_id"] for _, e in reportes.items) == sorted([str(a), str(b)])
    assert base.sqls.count(SQL_VENCER) == 2 and SQL_PODA_OUTBOX in base.sqls


async def test_si_falla_el_listado_de_negocios_se_reporta_y_la_poda_sigue():
    base = BaseFalsa(vencidos=[fila(uuid.uuid4())], fallan={SQL_NEGOCIOS})
    reportes = Reportes()
    r = await ejecutar(base, reportar=reportes)
    assert (r.fallos, r.vencidos, r.sesiones_borradas, r.outbox_podadas) == (1, 0, 3, 7)
    assert reportes.items == [("no se pudo listar los negocios con vencimientos", {"motivo": "RuntimeError"})]
    assert SQL_VENCER not in base.sqls


@pytest.mark.parametrize(
    ("falla", "esperado"),
    [
        (SQL_NEGOCIOS, "no se pudo listar los negocios con vencimientos"),
        (SQL_VENCER, "no se pudo vencer turnos"),
        (SQL_CAMBIOS, "no se pudo vencer cambios de horario"),
        (SQL_PODA_SESIONES, "no se pudo podar sesiones del bot"),
        (SQL_PODA_OUTBOX, "no se pudo podar el outbox de avisos"),
        (SQL_PODA_WEB, "no se pudo podar los datos efímeros de la web"),
        (SQL_PODA_ESPERA, "no se pudo podar la lista de espera"),
        (SQL_PODA_ENLACES, "no se pudo podar los enlaces de turno"),
        (SQL_PODA_ENVIOS, "no se pudo podar los envíos manuales"),
        (SQL_PODA_GLOBAL, "no se pudo podar el tope general de pedidos"),
    ],
)
async def test_un_paso_que_falla_se_reporta_sin_datos_y_no_corta_los_demas(falla, esperado):
    t = uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(t)], cambios=[fila(t)], fallan={falla})
    reportes = Reportes()
    r = await ejecutar(base, reportar=reportes)
    assert r.fallos == 1 and r.exit_code == 1 and not r.ok
    (descripcion, etiquetas) = reportes.items[0]
    assert descripcion == esperado and etiquetas["motivo"] == "RuntimeError" and len(reportes.items) == 1
    podas = {SQL_PODA_SESIONES, SQL_PODA_OUTBOX, SQL_PODA_WEB, SQL_PODA_ESPERA, SQL_PODA_ENLACES, SQL_PODA_ENVIOS}
    podas.add(SQL_PODA_GLOBAL)
    assert podas <= set(base.sqls)  # la poda corrió igual
    assert MOTIVO_PII not in json.dumps(reportes.items)


async def test_si_falla_vencer_el_resto_cuenta_sus_filas_y_los_contadores_no_quedan_negativos():
    base = BaseFalsa(cambios=[fila(uuid.uuid4())], fallan={SQL_VENCER})
    r = await ejecutar(base, reportar=Reportes())
    assert (r.vencidos, r.avisos_encolados, r.sin_aviso) == (0, 0, 0)
    assert (r.cambios_vencidos, r.cambios_avisos_encolados) == (1, 1)


async def test_sin_vencidos_no_hace_nada():
    r = await ejecutar(BaseFalsa(sesiones=0, podadas=0), reportar=Reportes())
    assert (r.vencidos, r.avisos_encolados, r.cambios_vencidos, r.fallos, r.exit_code) == (0, 0, 0, 0, 0)


async def test_el_resumen_de_la_corrida_se_loguea_con_todos_los_contadores_y_sin_datos_personales(caplog):
    a = uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(a, False)], cambios=[fila(a)])
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        await ejecutar(base, reportar=Reportes())
    (registro,) = [x for x in caplog.records if x.getMessage() == "vencimiento_terminado"]
    campos = {k: v for k, v in vars(registro).items() if k in registro.__dict__ and not k.startswith("_")}
    for clave, valor in {
        "vencidos": 2,
        "avisos_encolados": 1,
        "sin_aviso": 1,
        "cambios_vencidos": 1,
        "cambios_avisos_encolados": 1,
        "cambios_sin_aviso": 0,
        "fallos": 0,
        "sesiones_borradas": 3,
        "outbox_podadas": 7,
        "web_codigos_borrados": 4,
        "web_reservas_ip_borradas": 5,
        "web_fallos_borrados": 6,
        "web_claves_borradas": 8,
        "web_cambios_email_borrados": 9,
        "espera_pedidos_borrados": 10,
        "espera_avisos_borrados": 11,
        "enlaces_turno_borrados": 12,
        "confirmaciones_borradas": 13,
        "envios_manuales_borrados": 14,
        "web_pedidos_globales_borrados": 15,
    }.items():
        assert campos[clave] == valor, clave
    assert str(a) not in json.dumps({k: str(v) for k, v in campos.items()})


async def test_la_poda_global_de_la_web_cuenta_lo_borrado_por_tabla():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert (r.web_codigos_borrados, r.web_reservas_ip_borradas, r.web_fallos_borrados, r.web_claves_borradas) == (
        4,
        5,
        6,
        8,
    )
    assert r.fallos == 0


async def test_la_poda_global_informa_las_solicitudes_de_cambio_de_email_borradas():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert r.web_cambios_email_borrados == 9
    r = await ejecutar(BaseFalsa(web={"codigos": 1, "reservas_ip": 1, "fallos": 1, "claves": 1, "cambios_email": None}))
    assert r.web_cambios_email_borrados == 0 and r.fallos == 0


async def test_la_poda_global_corre_aunque_no_haya_nada_que_vencer_ni_negocios():
    base = BaseFalsa(
        web={"codigos": 0, "reservas_ip": 0, "fallos": 0, "claves": 0, "cambios_email": 0}, sesiones=0, podadas=0
    )
    r = await ejecutar(base, reportar=Reportes())
    assert SQL_PODA_WEB in base.sqls and SQL_VENCER not in base.sqls
    assert (r.web_codigos_borrados, r.web_claves_borradas, r.fallos, r.exit_code) == (0, 0, 0, 0)


async def test_si_la_poda_global_no_devuelve_fila_se_cuenta_cero_y_no_es_un_fallo():
    r = await ejecutar(BaseFalsa(web={}), reportar=Reportes())
    assert (r.web_codigos_borrados, r.web_reservas_ip_borradas, r.web_fallos_borrados, r.web_claves_borradas) == (
        0,
        0,
        0,
        0,
    )
    assert r.fallos == 0


async def test_si_falla_la_poda_global_el_resto_del_job_sigue_queda_registrada_y_sin_datos(caplog):
    t = uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(t)], cambios=[fila(t)], fallan={SQL_PODA_WEB})
    reportes = Reportes()
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        r = await ejecutar(base, reportar=reportes)
    assert (r.vencidos, r.cambios_vencidos, r.sesiones_borradas, r.outbox_podadas) == (1, 1, 3, 7)
    assert (r.fallos, r.exit_code) == (1, 1)
    assert reportes.items == [("no se pudo podar los datos efímeros de la web", {"motivo": "RuntimeError"})]
    (x,) = [x for x in caplog.records if x.getMessage() == "vencimiento_fallo"]
    assert (x.motivo, x.descripcion) == ("RuntimeError", "no se pudo podar los datos efímeros de la web")
    assert (r.web_codigos_borrados, r.web_claves_borradas) == (0, 0)
    assert MOTIVO_PII not in caplog.text + json.dumps(reportes.items)


async def test_si_falla_lo_anterior_la_poda_global_corre_igual():
    base = BaseFalsa(vencidos=[fila(uuid.uuid4())], fallan={SQL_NEGOCIOS, SQL_PODA_SESIONES, SQL_PODA_OUTBOX})
    r = await ejecutar(base, reportar=Reportes())
    assert r.fallos == 3 and r.web_claves_borradas == 8


async def test_la_poda_global_no_recibe_parametros_ni_se_ejecuta_mas_de_una_vez_por_corrida():
    base = BaseFalsa(vencidos=[fila(uuid.uuid4()), fila(uuid.uuid4())])
    await ejecutar(base, reportar=Reportes())
    assert [a for sql, a in base.sentencias if sql == SQL_PODA_WEB] == [()]


async def test_la_poda_de_la_lista_de_espera_cuenta_lo_borrado_y_sin_fila_es_cero():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert (r.espera_pedidos_borrados, r.espera_avisos_borrados, r.fallos) == (10, 11, 0)
    r = await ejecutar(BaseFalsa(espera={}), reportar=Reportes())
    assert (r.espera_pedidos_borrados, r.espera_avisos_borrados, r.fallos) == (0, 0, 0)


async def test_la_poda_de_los_enlaces_de_turno_cuenta_lo_borrado_y_sin_fila_es_cero():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert (r.enlaces_turno_borrados, r.confirmaciones_borradas, r.fallos) == (12, 13, 0)
    r = await ejecutar(BaseFalsa(enlaces={}), reportar=Reportes())
    assert (r.enlaces_turno_borrados, r.confirmaciones_borradas, r.fallos) == (0, 0, 0)


async def test_la_poda_de_los_envios_manuales_cuenta_lo_borrado_y_sin_resultado_es_cero():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert (r.envios_manuales_borrados, r.fallos) == (14, 0)
    r = await ejecutar(BaseFalsa(envios=None), reportar=Reportes())
    assert (r.envios_manuales_borrados, r.fallos) == (0, 0)


async def test_la_poda_del_tope_general_cuenta_lo_borrado_y_sin_resultado_es_cero():
    r = await ejecutar(BaseFalsa(), reportar=Reportes())
    assert (r.web_pedidos_globales_borrados, r.fallos) == (15, 0)
    r = await ejecutar(BaseFalsa(pedidos_globales=None), reportar=Reportes())
    assert (r.web_pedidos_globales_borrados, r.fallos) == (0, 0)


def _eventos_por_negocio(caplog):
    return {
        x.tenant_id: {k: getattr(x, k) for k in ("vencidos", "avisos_encolados", "cambios_vencidos", "sin_aviso")}
        for x in caplog.records
        if x.getMessage() == "vencimiento_negocio"
    }


async def test_cada_negocio_con_vencidos_tiene_su_evento_de_log_con_su_tenant_id_y_sus_propios_contadores(caplog):
    a, b, sin_nada = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(a, con_aviso=False), fila(b)], cambios=[fila(b), fila(b)])
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        await ejecutar(base, reportar=Reportes())
    assert _eventos_por_negocio(caplog) == {
        str(a): {"vencidos": 2, "avisos_encolados": 1, "cambios_vencidos": 0, "sin_aviso": 1},
        str(b): {"vencidos": 1, "avisos_encolados": 1, "cambios_vencidos": 2, "sin_aviso": 0},
    }
    assert str(sin_nada) not in caplog.text


async def test_sin_vencidos_no_hay_eventos_por_negocio(caplog):
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        await ejecutar(BaseFalsa(), reportar=Reportes())
    assert _eventos_por_negocio(caplog) == {}


async def test_los_eventos_por_negocio_no_llevan_ids_de_turno_ni_de_outbox(caplog):
    a = uuid.uuid4()
    fila_a = fila(a)
    base = BaseFalsa(vencidos=[fila_a])
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        await ejecutar(base, reportar=Reportes())
    assert str(fila_a["booking_id"]) not in caplog.text and str(fila_a["outbox_id"]) not in caplog.text


async def test_si_falla_vencer_los_cambios_igual_se_loguean_por_negocio(caplog):
    b = uuid.uuid4()
    base = BaseFalsa(cambios=[fila(b)], fallan={SQL_VENCER})
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        await ejecutar(base, reportar=Reportes())
    assert _eventos_por_negocio(caplog) == {
        str(b): {"vencidos": 0, "avisos_encolados": 0, "cambios_vencidos": 1, "sin_aviso": 0}
    }


async def test_un_fallo_se_loguea_con_el_tipo_del_error_y_nunca_con_su_mensaje(caplog):
    base = BaseFalsa(vencidos=[fila(uuid.uuid4())], fallan={SQL_VENCER})
    with caplog.at_level(logging.ERROR, logger="jobs_vencimiento"):
        await ejecutar(base, reportar=Reportes())
    (registro,) = [x for x in caplog.records if x.getMessage() == "vencimiento_fallo"]
    assert registro.motivo == "RuntimeError" and registro.descripcion == "no se pudo vencer turnos"
    assert MOTIVO_PII not in caplog.text


def _fuentes_del_job():
    import jobs_vencimiento

    raiz = pathlib.Path(jobs_vencimiento.__file__).parent
    return {p.name: p.read_text(encoding="utf-8") for p in raiz.glob("*.py")}


def test_sin_select_directo_a_tablas():
    fuente = "\n".join(_fuentes_del_job().values())
    # `from public.<función>(` es una llamada a función; sin paréntesis sería una tabla.
    assert not re.search(r"(?i)\bfrom\s+public\.\w+\b(?!\()", fuente)
    assert not re.search(r"(?i)\b(insert\s+into|update\s+public|delete\s+from)\b", fuente)


def test_el_job_no_importa_nada_de_envio_ni_de_credenciales():
    prohibidos = {"httpx", "platform_notifications", "platform_secrets", "turnos_negocio", "turnos_email", "telegram"}
    for nombre, fuente in _fuentes_del_job().items():
        importados = set()
        for nodo in ast.walk(ast.parse(fuente)):
            if isinstance(nodo, ast.Import):
                importados |= {a.name.split(".")[0] for a in nodo.names}
            elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                importados.add(nodo.module.split(".")[0])
        assert not importados & prohibidos, f"{nombre} importa {importados & prohibidos}"


def test_el_job_no_llama_a_las_funciones_del_outbox_que_ahora_son_del_enviador():
    fuente = "\n".join(_fuentes_del_job().values())
    for nombre in ("claim_notification_outbox", "resolve_outbox_delivery"):
        assert not re.search(rf"""["'`(\s]{nombre}\(|public\.{nombre}""", fuente), nombre


def test_main_sin_configuracion_sale_con_error(monkeypatch):
    from jobs_vencimiento.__main__ import main

    monkeypatch.delenv("SCHEDULER_DATABASE_URL", raising=False)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert main() == 1


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(None, 30), ("45", 45), ("0", 30), ("366", 30), ("1", 1), ("365", 365), ("abc", 30), ("", 30)],
)
def test_la_retencion_del_outbox_se_acota_a_lo_que_acepta_la_base(monkeypatch, valor, esperado):
    from jobs_vencimiento.__main__ import _entero
    from jobs_vencimiento.proceso import RETENCION_OUTBOX_DIAS_POR_DEFECTO

    if valor is None:
        monkeypatch.delenv("OUTBOX_RETENCION_DIAS", raising=False)
    else:
        monkeypatch.setenv("OUTBOX_RETENCION_DIAS", valor)
    assert _entero("OUTBOX_RETENCION_DIAS", RETENCION_OUTBOX_DIAS_POR_DEFECTO, 1, 365) == esperado


class Checkins:
    def __init__(self):
        self.llamadas: list[dict] = []

    def __call__(self, **kwargs):
        self.llamadas.append(kwargs)
        return "check-in-1"


async def test_el_monitor_de_cron_usa_el_slug_y_el_horario_de_vencimiento_y_queda_ok():
    from jobs_vencimiento.proceso import CRON_POR_DEFECTO, MONITOR_SLUG, ejecutar_con_monitor_vencimiento

    checkins = Checkins()

    async def operacion():
        return Resultado()

    resultado = await ejecutar_con_monitor_vencimiento(operacion, checkin=checkins)

    assert resultado.exit_code == 0
    assert CRON_POR_DEFECTO == "*/15 * * * *"
    inicio, fin = checkins.llamadas
    assert inicio["monitor_slug"] == MONITOR_SLUG == "vencimiento-turnos"
    assert inicio["status"] == "in_progress"
    assert inicio["monitor_config"]["schedule"] == {"type": "crontab", "value": "*/15 * * * *"}
    assert fin["monitor_slug"] == MONITOR_SLUG and fin["status"] == "ok" and fin["check_in_id"] == "check-in-1"


async def test_el_monitor_de_cron_queda_en_error_si_hubo_fallos_o_la_corrida_lanza():
    from jobs_vencimiento.proceso import ejecutar_con_monitor_vencimiento

    checkins = Checkins()

    async def con_fallos():
        return Resultado(fallos=1)

    await ejecutar_con_monitor_vencimiento(con_fallos, checkin=checkins)
    assert checkins.llamadas[-1]["status"] == "error"

    checkins = Checkins()

    async def lanza():
        raise RuntimeError("caida")

    with pytest.raises(RuntimeError):
        await ejecutar_con_monitor_vencimiento(lanza, checkin=checkins)
    assert checkins.llamadas[-1]["status"] == "error"


async def test_el_horario_del_monitor_se_puede_sobreescribir():
    from jobs_vencimiento.proceso import ejecutar_con_monitor_vencimiento

    checkins = Checkins()

    async def operacion():
        return Resultado()

    await ejecutar_con_monitor_vencimiento(operacion, checkin=checkins, cron="*/30 * * * *")
    assert checkins.llamadas[0]["monitor_config"]["schedule"]["value"] == "*/30 * * * *"


def test_main_usa_vencimiento_cron_y_sin_variable_el_horario_por_defecto(monkeypatch):
    from jobs_vencimiento.__main__ import _cron

    monkeypatch.delenv("VENCIMIENTO_CRON", raising=False)
    assert _cron() == "*/15 * * * *"
    monkeypatch.setenv("VENCIMIENTO_CRON", "*/10 * * * *")
    assert _cron() == "*/10 * * * *"
    monkeypatch.setenv("VENCIMIENTO_CRON", "  ")
    assert _cron() == "*/15 * * * *"


# --- una sola instancia a la vez ---------------------------------------------------------------------------


class _TransaccionDelCandado:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


class _ConexionConCandado(ConexionFalsa):
    def transaction(self):
        return _TransaccionDelCandado()

    async def fetchval(self, sql, *args):
        if "pg_try_advisory_xact_lock" in sql:
            self.base.sentencias.append((sql, args))
            return self.base.candado_libre
        return await super().fetchval(sql, *args)


class BaseConCandado(BaseFalsa):
    def __init__(self, *args, candado_libre=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.candado_libre = candado_libre

    @asynccontextmanager
    async def acquire(self):
        yield _ConexionConCandado(self)


async def test_con_el_candado_libre_la_corrida_se_ejecuta_normalmente():
    t = uuid.uuid4()
    base = BaseConCandado(vencidos=[fila(t)])
    r = await ejecutar_unico(base, reportar=Reportes())
    assert (r.omitida, r.vencidos, r.exit_code) == (False, 1, 0)


async def test_si_otra_instancia_corre_sale_limpia_sin_tocar_nada_y_lo_deja_en_el_log(caplog):
    base = BaseConCandado(vencidos=[fila(uuid.uuid4())], candado_libre=False)
    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        r = await ejecutar_unico(base, reportar=Reportes())
    assert (r.omitida, r.vencidos, r.fallos, r.exit_code, r.ok) == (True, 0, 0, 0, True)
    assert [s for s in base.sqls if "advisory" not in s] == []  # ni listó negocios ni podó nada
    (registro,) = [x for x in caplog.records if x.getMessage() == "job_omitido"]
    assert registro.job == "vencimiento" and registro.motivo == "otra_instancia_en_curso"


async def test_un_error_al_tomar_el_candado_no_se_traga_y_la_corrida_no_empieza():
    base = BaseConCandado()

    class Roto(_ConexionConCandado):
        async def fetchval(self, sql, *args):
            raise ConnectionError("sin base")

    @asynccontextmanager
    async def acquire():
        yield Roto(base)

    base.acquire = acquire
    with pytest.raises(ConnectionError):
        await ejecutar_unico(base, reportar=Reportes())
    assert base.sqls == []
