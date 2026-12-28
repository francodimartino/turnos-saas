"""Reaplicar borrados tras restaurar un backup: plan, simulación, clasificación de errores y salida (sin base).

La prueba con base real (restaurar una copia anterior y reaplicar) está en
`tests/integracion/test_reaplicar_borrados.py`.
"""

import importlib.util
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
UTC = timezone.utc  # noqa: UP017  (compatible con Python 3.10)


def _cargar():
    spec = importlib.util.spec_from_file_location("reaplicar_borrados", RAIZ / "scripts" / "reaplicar_borrados.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo  # los dataclasses del script resuelven sus anotaciones por el módulo
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def rb():
    return _cargar()


T1, T2 = uuid.uuid4(), uuid.uuid4()
DESDE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class ErrorBase(Exception):
    """Imita un error de asyncpg: lleva `sqlstate` y el mensaje del servidor."""

    def __init__(self, sqlstate, mensaje=""):
        super().__init__(mensaje)
        self.sqlstate = sqlstate


class Transaccion:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class ConexionFalsa:
    def __init__(self):
        self.sentencias = []

    def transaction(self):
        return Transaccion()

    async def execute(self, sql, *args):
        self.sentencias.append((sql, args))
        return "OK"

    async def fetch(self, sql, *args):
        self.sentencias.append((sql, args))
        return []

    async def fetchval(self, sql, *args):
        self.sentencias.append((sql, args))
        return uuid.uuid4()


# ---------------------------------------------------------------------------
# fecha
# ---------------------------------------------------------------------------
def test_la_fecha_admite_dia_solo_instante_con_zona_y_z(rb):
    ahora = datetime(2026, 12, 22, tzinfo=UTC)
    assert rb.parsear_fecha("2026-12-01", ahora) == datetime(2026, 12, 1, tzinfo=UTC)
    assert rb.parsear_fecha("2026-12-01T12:00:00Z", ahora) == DESDE
    assert rb.parsear_fecha("2026-12-01T09:00:00-03:00", ahora) == DESDE


@pytest.mark.parametrize("texto", ["", "   ", "ayer", "2026-13-01", "2026-12-01T12:00:00", "01/12/2026"])
def test_una_fecha_invalida_o_sin_zona_es_un_error_de_dominio(rb, texto):
    with pytest.raises(rb.ErrorReaplicado) as e:
        rb.parsear_fecha(texto, datetime(2026, 12, 22, tzinfo=UTC))
    assert e.value.codigo == "fecha_invalida"


def test_una_fecha_futura_se_rechaza(rb):
    with pytest.raises(rb.ErrorReaplicado) as e:
        rb.parsear_fecha("2027-01-01", datetime(2026, 12, 22, tzinfo=UTC))
    assert e.value.codigo == "fecha_futura"


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------
def _anon(tenant, cliente, minutos):
    return {"tenant_id": tenant, "entity_id": cliente, "created_at": DESDE + timedelta(minutes=minutos)}


def _purga(tenant, minutos):
    return {"tenant_id": tenant, "created_at": DESDE + timedelta(minutes=minutos)}


def test_las_consultas_toman_los_registros_desde_la_fecha_inclusive(rb):
    for sql in (rb.SQL_ANONIMIZACIONES, rb.SQL_PURGAS):
        assert "created_at >= $1" in sql
        assert "created_at > $1" not in sql


def test_un_registro_exactamente_en_la_fecha_desde_entra_al_plan(rb):
    a = uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 0)], [_purga(T2, 0)])
    assert [x.end_customer_id for x in plan.anonimizaciones] == [a]
    assert [x.tenant_id for x in plan.purgas] == [T2]


def test_el_plan_sin_registros_queda_vacio(rb):
    plan = rb.armar_plan(DESDE, [], [])
    assert plan.anonimizaciones == [] and plan.purgas == []


def test_el_plan_quita_duplicados_y_ordena_por_fecha(rb):
    a, b = uuid.uuid4(), uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, b, 30), _anon(T1, a, 10), _anon(T1, b, 5)], [])
    assert [x.end_customer_id for x in plan.anonimizaciones] == [b, a]
    assert len(plan.anonimizaciones) == 2


def test_el_plan_no_repite_una_purga_y_deja_fuera_a_las_personas_de_ese_negocio(rb):
    a, b = uuid.uuid4(), uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1), _anon(T2, b, 2)], [_purga(T1, 3), _purga(T1, 9)])
    assert [p.tenant_id for p in plan.purgas] == [T1]
    assert [x.end_customer_id for x in plan.anonimizaciones] == [b]


def test_el_plan_ignora_registros_sin_negocio_o_sin_persona(rb):
    plan = rb.armar_plan(DESDE, [_anon(None, uuid.uuid4(), 1), _anon(T1, None, 2)], [_purga(None, 3)])
    assert plan.anonimizaciones == [] and plan.purgas == []


def test_la_lista_exportada_se_lee_igual_que_se_escribio(rb):
    a = uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1)], [_purga(T2, 2)])
    assert rb.plan_desde_json(rb.plan_a_json(plan)) == plan


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "no es json",
        "[]",
        '{"desde": "2026-12-01T12:00:00+00:00"}',
        json.dumps({"desde": "x", "anonimizaciones": [], "purgas": []}),
        json.dumps({"desde": DESDE.isoformat(), "anonimizaciones": [{"tenant_id": "x"}], "purgas": []}),
        json.dumps({"desde": DESDE.isoformat(), "anonimizaciones": [], "purgas": [{"tenant_id": 5}]}),
    ],
)
def test_una_lista_ilegible_es_un_error_de_dominio(rb, texto):
    with pytest.raises(rb.ErrorReaplicado) as e:
        rb.plan_desde_json(texto)
    assert e.value.codigo == "lista_invalida"


async def test_leer_el_plan_pasa_la_fecha_y_arma_el_plan(rb):
    a = uuid.uuid4()

    class Auditoria(ConexionFalsa):
        async def fetch(self, sql, *args):
            self.sentencias.append((sql, args))
            return [_purga(T2, 2)] if "tenant_purge_step" in sql else [_anon(T1, a, 1)]

    con = Auditoria()
    plan = await rb.leer_plan(con, DESDE)
    assert [x.end_customer_id for x in plan.anonimizaciones] == [a]
    assert [p.tenant_id for p in plan.purgas] == [T2]
    assert all(args == (DESDE,) for _, args in con.sentencias)


async def test_leer_el_plan_con_la_base_caida_es_un_error_de_dominio(rb):
    class Caida(ConexionFalsa):
        async def fetch(self, sql, *args):
            raise OSError("sin red")

    with pytest.raises(rb.ErrorReaplicado) as e:
        await rb.leer_plan(Caida(), DESDE)
    assert e.value.codigo == "auditoria_inaccesible"


# ---------------------------------------------------------------------------
# reaplicar
# ---------------------------------------------------------------------------
async def test_la_simulacion_no_toca_la_base_destino(rb):
    a = uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1)], [_purga(T2, 2)])
    anon, purga = ConexionFalsa(), ConexionFalsa()
    res = await rb.reaplicar(plan, anon, purga, aplicar=False)
    assert anon.sentencias == [] and purga.sentencias == []
    assert [i.estado for i in res.items] == ["pendiente", "pendiente"]
    assert res.fallidas == 0


async def test_aplicar_usa_las_funciones_con_el_negocio_en_contexto(rb):
    a = uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1)], [_purga(T2, 2)])
    anon, purga = ConexionFalsa(), ConexionFalsa()
    res = await rb.reaplicar(plan, anon, purga, aplicar=True)
    sql_anon = [s for s, _ in anon.sentencias]
    assert any("lock_timeout" in s for s in sql_anon)
    assert any("app.current_tenant_id" in s for s in sql_anon)
    assert any("public.anonymize_end_customer" in s for s in sql_anon)
    assert (str(T1),) in [args for _, args in anon.sentencias]
    assert any("public.purge_tenant_data" in s for s, _ in purga.sentencias)
    assert [i.estado for i in res.items] == ["aplicada", "aplicada"]


@pytest.mark.parametrize(
    ("error", "estado", "motivo"),
    [
        (ErrorBase("42501", "tenant mismatch: end_customer inexistente o de otro tenant"), "omitida", "no_existe"),
        (ErrorBase("P0002", "end_customer inexistente"), "omitida", "no_existe"),
        (ErrorBase("P0002", "tenant inexistente"), "omitida", "no_existe"),
        (ErrorBase("23514", "purga rechazada: el tenant no está inactive ni en purga"), "omitida", "no_purgable"),
        (ErrorBase("55P03", "no se pudo bloquear"), "fallida", "bloqueada"),
        (ErrorBase("42501", "permission denied for function"), "fallida", "sin_permiso"),
        (ErrorBase("XX000", "otra cosa"), "fallida", "error_base"),
        (OSError("conexión cortada"), "fallida", "base_inaccesible"),
        (TimeoutError("lento"), "fallida", "base_inaccesible"),
    ],
)
def test_clasificar_traduce_cada_falla_a_un_estado_y_un_motivo(rb, error, estado, motivo):
    assert rb.clasificar(error) == (estado, motivo)


class FallaAlEjecutar(ConexionFalsa):
    def __init__(self, error):
        super().__init__()
        self.error = error

    async def execute(self, sql, *args):
        if "anonymize_end_customer" in sql or "purge_tenant_data" in sql:
            raise self.error
        return await super().execute(sql, *args)

    async def fetch(self, sql, *args):
        if "purge_tenant_data" in sql:
            raise self.error
        return await super().fetch(sql, *args)


async def test_una_falla_de_un_item_no_corta_a_los_demas_y_queda_registrada(rb):
    a, b = uuid.uuid4(), uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1), _anon(T1, b, 2)], [])

    class Primera(ConexionFalsa):
        llamadas = 0

        async def execute(self, sql, *args):
            if "anonymize_end_customer" in sql:
                Primera.llamadas += 1
                if Primera.llamadas == 1:
                    raise ErrorBase("55P03", "lock")
            return await super().execute(sql, *args)

    res = await rb.reaplicar(plan, Primera(), ConexionFalsa(), aplicar=True)
    assert [i.estado for i in res.items] == ["fallida", "aplicada"]
    assert res.fallidas == 1
    assert res.items[0].motivo == "bloqueada"


async def test_una_persona_inexistente_en_la_copia_se_omite_sin_error(rb):
    plan = rb.armar_plan(DESDE, [_anon(T1, uuid.uuid4(), 1)], [])
    con = FallaAlEjecutar(ErrorBase("42501", "tenant mismatch: end_customer inexistente o de otro tenant"))
    res = await rb.reaplicar(plan, con, ConexionFalsa(), aplicar=True)
    assert [(i.estado, i.motivo) for i in res.items] == [("omitida", "no_existe")]
    assert res.fallidas == 0


async def test_la_purga_informa_las_cuentas_y_el_logo_que_quedan_para_el_job(rb):
    class Devuelve(ConexionFalsa):
        async def fetch(self, sql, *args):
            self.sentencias.append((sql, args))
            return [
                {"auth_user_id": uuid.uuid4(), "logo_ruta": "x/logo.png"},
                {"auth_user_id": None, "logo_ruta": None},
            ]

    plan = rb.armar_plan(DESDE, [], [_purga(T1, 1)])
    res = await rb.reaplicar(plan, ConexionFalsa(), Devuelve(), aplicar=True)
    assert res.items[0].estado == "aplicada"
    assert res.items[0].detalle == {"cuentas_pendientes": 1, "logo_pendiente": True}


async def test_el_resumen_no_incluye_datos_personales(rb):
    plan = rb.armar_plan(DESDE, [_anon(T1, uuid.uuid4(), 1)], [_purga(T2, 2)])
    res = await rb.reaplicar(plan, ConexionFalsa(), ConexionFalsa(), aplicar=True)
    resumen = json.loads(rb.resumen_a_json(res))
    assert resumen["aplicadas"] == 2 and resumen["fallidas"] == 0
    assert set(resumen) >= {"aplicadas", "omitidas", "fallidas", "pendientes", "items"}


class FallaLaConstancia(ConexionFalsa):
    def __init__(self, fallas=10**6):
        super().__init__()
        self.fallas = fallas
        self.intentos = 0

    async def fetchval(self, sql, *args):
        if "marcar_borrado_reaplicado" in sql:
            self.intentos += 1
            if self.intentos <= self.fallas:
                raise ErrorBase("XX000", "falla")
        return await super().fetchval(sql, *args)


def _constancias(con):
    return [args for sql, args in con.sentencias if "marcar_borrado_reaplicado" in sql]


async def test_cada_borrado_aplicado_deja_su_constancia_con_la_conexion_de_purga(rb):
    a = uuid.uuid4()
    plan = rb.armar_plan(DESDE, [_anon(T1, a, 1)], [_purga(T2, 2)])
    anon, purga = ConexionFalsa(), ConexionFalsa()
    await rb.reaplicar(plan, anon, purga, aplicar=True)
    assert _constancias(anon) == []
    assert sorted(c[1] for c in _constancias(purga)) == ["end_customers", "tenants"]
    assert (T2, "tenants", T2, rb.MOTIVO_CONSTANCIA) in _constancias(purga)
    assert (T1, "end_customers", a, rb.MOTIVO_CONSTANCIA) in _constancias(purga)


async def test_la_simulacion_y_los_omitidos_no_dejan_constancia(rb):
    plan = rb.armar_plan(DESDE, [_anon(T1, uuid.uuid4(), 1)], [])
    purga = ConexionFalsa()
    await rb.reaplicar(plan, ConexionFalsa(), purga, aplicar=False)
    con = FallaAlEjecutar(ErrorBase("P0002", "inexistente"))
    await rb.reaplicar(plan, con, purga, aplicar=True)
    assert _constancias(purga) == []


async def test_si_la_constancia_de_una_purga_falla_la_purga_queda_fallida_y_sigue_el_resto(rb):
    plan = rb.armar_plan(DESDE, [_anon(T1, uuid.uuid4(), 1)], [_purga(T2, 2)])
    purga = FallaLaConstancia(fallas=1)
    res = await rb.reaplicar(plan, ConexionFalsa(), purga, aplicar=True)
    assert [(i.tipo, i.estado, i.motivo) for i in res.items] == [
        ("purga", "fallida", "constancia_fallida"),
        ("anonimizacion", "aplicada", None),
    ]


async def test_la_constancia_de_una_anonimizacion_se_reintenta_y_si_no_se_logra_se_informa(rb):
    plan = rb.armar_plan(DESDE, [_anon(T1, uuid.uuid4(), 1)], [])
    res = await rb.reaplicar(plan, ConexionFalsa(), FallaLaConstancia(fallas=1), aplicar=True)
    assert [i.estado for i in res.items] == ["aplicada"]
    res = await rb.reaplicar(plan, ConexionFalsa(), FallaLaConstancia(), aplicar=True)
    assert [(i.estado, i.motivo) for i in res.items] == [("fallida", "constancia_fallida")]
    assert res.fallidas == 1


# ---------------------------------------------------------------------------
# línea de comandos
# ---------------------------------------------------------------------------
async def test_sin_fecha_ni_lista_es_un_error_de_uso(rb, capsys):
    assert await rb.principal([], {}) == 2
    assert "fecha_o_lista_requerida" in capsys.readouterr().err


async def test_fecha_y_lista_juntas_son_un_error_de_uso(rb, capsys):
    assert await rb.principal(["--fecha", "2026-12-01", "--lista", "x.json"], {}) == 2
    assert "fecha_o_lista_exclusivas" in capsys.readouterr().err


async def test_falta_la_conexion_de_auditoria(rb, capsys):
    assert await rb.principal(["--fecha", "2026-12-01"], {}) == 2
    assert "falta_configuracion" in capsys.readouterr().err


async def test_una_lista_inexistente_es_un_error_de_dominio(rb, capsys, tmp_path):
    assert await rb.principal(["--lista", str(tmp_path / "no-existe.json")], {}) == 2
    assert "lista_invalida" in capsys.readouterr().err


async def test_con_lista_y_sin_aplicar_solo_simula_y_no_pide_conexiones(rb, capsys, tmp_path):
    a = uuid.uuid4()
    archivo = tmp_path / "borrados.json"
    archivo.write_text(rb.plan_a_json(rb.armar_plan(DESDE, [_anon(T1, a, 1)], [_purga(T2, 2)])), encoding="utf-8")
    assert await rb.principal(["--lista", str(archivo)], {}) == 0
    resumen = json.loads(capsys.readouterr().out)
    assert resumen["pendientes"] == 2 and resumen["aplicadas"] == 0


async def test_aplicar_sin_las_conexiones_de_destino_es_un_error_de_dominio(rb, capsys, tmp_path):
    archivo = tmp_path / "borrados.json"
    archivo.write_text(rb.plan_a_json(rb.armar_plan(DESDE, [], [])), encoding="utf-8")
    assert await rb.principal(["--lista", str(archivo), "--aplicar"], {}) == 2
    assert "falta_configuracion" in capsys.readouterr().err


@pytest.mark.parametrize("sufijo", ["", "?sslmode=require", "?sslmode=verify-full"])
async def test_la_conexion_exige_tls_verificado_y_no_filtra_la_url(rb, sufijo):
    url = f"postgresql://postgres:clave-secreta-x@127.0.0.1:1/postgres{sufijo}"
    with pytest.raises(rb.ErrorReaplicado) as e:
        await rb._conectar({"AUDITORIA_DATABASE_URL": url}, "AUDITORIA_DATABASE_URL")
    assert e.value.codigo == "falta_configuracion"
    assert "verify-full" in str(e.value)
    assert "clave-secreta-x" not in str(e.value)
