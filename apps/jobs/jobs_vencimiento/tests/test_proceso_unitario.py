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

from jobs_vencimiento import Resultado, ejecutar

SQL_VENCER = "select * from public.expire_pending_bookings()"
SQL_CAMBIOS = "select * from public.revert_expired_booking_changes()"
SQL_PODA_SESIONES = "select public.prune_bot_sessions()"
SQL_PODA_OUTBOX = "select public.prune_notification_outbox($1)"
MOTIVO_PII = "5491155550001"  # un dato del cliente que jamás tiene que aparecer en un reporte ni en un log


class ConexionFalsa:
    def __init__(self, base):
        self.base = base

    async def fetch(self, sql, *args):
        self.base.sentencias.append((sql, args))
        if sql in self.base.fallan:
            raise RuntimeError(f"roto con {MOTIVO_PII}")
        if sql == SQL_VENCER:
            return self.base.vencidos
        if sql == SQL_CAMBIOS:
            return self.base.cambios
        raise AssertionError(f"el job no puede ejecutar: {sql}")

    async def fetchval(self, sql, *args):
        self.base.sentencias.append((sql, args))
        if sql in self.base.fallan:
            raise RuntimeError(f"roto con {MOTIVO_PII}")
        if sql == SQL_PODA_SESIONES:
            return self.base.sesiones
        if sql == SQL_PODA_OUTBOX:
            return self.base.podadas
        raise AssertionError(f"el job no puede ejecutar: {sql}")

    async def execute(self, sql, *args):
        raise AssertionError(f"el job no ejecuta sentencias propias: {sql}")


class BaseFalsa:
    def __init__(self, vencidos=(), cambios=(), sesiones=3, podadas=7, fallan=()):
        self.vencidos = list(vencidos)
        self.cambios = list(cambios)
        self.sesiones = sesiones
        self.podadas = podadas
        self.fallan = set(fallan)
        self.sentencias: list[tuple[str, tuple]] = []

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


async def test_el_job_solo_ejecuta_las_cuatro_funciones_de_vencimiento_y_poda_en_ese_orden():
    base = BaseFalsa(vencidos=[fila(uuid.uuid4())], cambios=[fila(uuid.uuid4())])
    await ejecutar(base, retencion_outbox_dias=45)
    assert base.sqls == [SQL_VENCER, SQL_CAMBIOS, SQL_PODA_SESIONES, SQL_PODA_OUTBOX]
    assert base.sentencias[-1][1] == (45,)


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


async def test_dos_tenants_con_vencidos_se_cuentan_sin_mezclar_y_el_job_no_les_pide_nada_por_tenant():
    a, b = uuid.uuid4(), uuid.uuid4()
    base = BaseFalsa(vencidos=[fila(a), fila(a), fila(b)], cambios=[fila(b)])
    r = await ejecutar(base)
    assert (r.vencidos, r.avisos_encolados, r.cambios_vencidos) == (3, 3, 1)
    assert all(not args for sql, args in base.sentencias if sql in {SQL_VENCER, SQL_CAMBIOS})


@pytest.mark.parametrize(
    ("falla", "esperado"),
    [
        (SQL_VENCER, "no se pudo vencer turnos"),
        (SQL_CAMBIOS, "no se pudo vencer cambios de horario"),
        (SQL_PODA_SESIONES, "no se pudo podar sesiones del bot"),
        (SQL_PODA_OUTBOX, "no se pudo podar el outbox de avisos"),
    ],
)
async def test_un_paso_que_falla_se_reporta_sin_datos_y_no_corta_los_demas(falla, esperado):
    base = BaseFalsa(vencidos=[fila(uuid.uuid4())], cambios=[fila(uuid.uuid4())], fallan={falla})
    reportes = Reportes()
    r = await ejecutar(base, reportar=reportes)
    assert r.fallos == 1 and r.exit_code == 1 and not r.ok
    assert reportes.items == [(esperado, {"motivo": "RuntimeError"})]
    assert len(base.sqls) == 4  # los cuatro pasos corrieron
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
    }.items():
        assert campos[clave] == valor, clave
    assert str(a) not in json.dumps({k: str(v) for k, v in campos.items()})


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
    base = BaseFalsa(fallan={SQL_VENCER})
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
