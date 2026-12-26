"""Repositorio de reservas con una conexión simulada: vencimiento, savepoint y traducción del exclusion constraint."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from platform_tenancy.testing import TransaccionPorExecute
from turnos_dominio import limites

from turnos_bot.reserva import repositorio

UTC = timezone.utc  # noqa: UP017
AHORA = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)


def test_el_vencimiento_es_el_minimo_entre_el_timeout_y_el_inicio_del_turno():
    lejos = AHORA + timedelta(days=3)
    cerca = AHORA + timedelta(hours=5)
    assert repositorio.calcular_vencimiento(AHORA, lejos, 24) == AHORA + timedelta(hours=24)
    assert repositorio.calcular_vencimiento(AHORA, cerca, 24) == cerca
    assert repositorio.calcular_vencimiento(AHORA, AHORA + timedelta(hours=24), 24) == AHORA + timedelta(hours=24)


class ErrorPg(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("error de base")
        self.sqlstate = sqlstate


class ConnFalsa(TransaccionPorExecute):
    def __init__(
        self, error: Exception | None = None, fila: dict | None = None, error_lock: Exception | None = None
    ) -> None:
        self.error, self.fila, self.error_lock = error, fila, error_lock
        self.liberados: list[dict] = []
        self.sentencias: list[str] = []

    async def execute(self, sql, *args):
        self.sentencias.append("lock" if "pg_advisory_xact_lock" in sql else sql)
        if self.error_lock and "pg_advisory_xact_lock" in sql:
            raise self.error_lock

    async def fetch(self, sql, *args):
        self.sentencias.append("liberar")
        return self.liberados

    async def fetchrow(self, sql, *args):
        self.sentencias.append("insert")
        if self.error:
            raise self.error
        return self.fila

    async def fetchval(self, sql, *args):
        return self.fila


DATOS = {
    "tenant_id": uuid.uuid4(),
    "end_customer_id": uuid.uuid4(),
    "servicio_id": uuid.uuid4(),
    "profesional_id": uuid.uuid4(),
    "inicio": AHORA + timedelta(days=1),
    "fin": AHORA + timedelta(days=1, minutes=30),
    "pending_expires_at": None,
}


async def test_el_insert_exitoso_libera_el_savepoint():
    conn = ConnFalsa(fila={"id": uuid.uuid4(), "status": "confirmed", "pending_expires_at": None})
    creado = await repositorio.crear_booking(conn, **DATOS)
    assert creado.status == "confirmed" and creado.pending_expires_at is None
    assert [s.split()[0] for s in conn.sentencias] == ["savepoint", "lock", "liberar", "insert", "release"]


async def test_la_violacion_del_exclusion_constraint_es_un_choque_no_un_error():
    conn = ConnFalsa(error=ErrorPg("23P01"))
    assert await repositorio.crear_booking(conn, **DATOS) is None
    # la transacción del webhook sigue sana: se volvió al savepoint
    assert conn.sentencias[-1].startswith("rollback to savepoint")


async def test_cualquier_otro_error_se_propaga():
    conn = ConnFalsa(error=ErrorPg("23503"))
    with pytest.raises(ErrorPg):
        await repositorio.crear_booking(conn, **DATOS)
    assert conn.sentencias[-1].startswith("rollback to savepoint")


def test_las_horas_de_aprobacion_no_se_duplican_en_el_bot_las_define_el_dominio():
    from turnos_dominio import cambios, settings_tenant

    from turnos_bot.reserva import flujo

    assert not hasattr(repositorio, "horas_aprobacion")
    assert not hasattr(repositorio, "HORAS_APROBACION_POR_DEFECTO")
    assert flujo.horas_aprobacion_cambio is cambios.horas_aprobacion_cambio
    rango = settings_tenant.RANGOS_ENTEROS_SETTINGS[settings_tenant.CLAVE_HORAS_APROBACION]
    assert cambios.REGLA_HORAS_APROBACION[1:3] == rango


async def test_el_lock_del_profesional_se_toma_dentro_del_savepoint_y_antes_del_insert():
    conn = ConnFalsa(fila={"id": uuid.uuid4(), "status": "confirmed", "pending_expires_at": None})
    await repositorio.crear_booking(conn, **DATOS)
    assert conn.sentencias.index("lock") == 1  # savepoint, lock, insert: el lock se libera con el rollback


@pytest.mark.parametrize("sqlstate", ["40P01", "40001"])
async def test_un_deadlock_o_serializacion_residual_es_un_choque_no_un_error(sqlstate):
    conn = ConnFalsa(error=ErrorPg(sqlstate))
    assert await repositorio.crear_booking(conn, **DATOS) is None
    assert conn.sentencias[-1].startswith("rollback to savepoint")


async def test_un_deadlock_al_tomar_el_lock_tambien_es_un_choque():
    conn = ConnFalsa(error_lock=ErrorPg("40P01"))
    assert await repositorio.crear_booking(conn, **DATOS) is None
    assert conn.sentencias[-1].startswith("rollback to savepoint")
    assert "insert" not in conn.sentencias


# --- límites de reserva revalidados en la misma transacción que el insert ---------------------------------


class ConnConConteos(ConnFalsa):
    """Responde el conteo de turnos activos / reservas de la última hora y el select de settings."""

    def __init__(self, activos=0, ultima_hora=0, settings=(None, None, None)):
        super().__init__(fila={"id": uuid.uuid4(), "status": "confirmed", "pending_expires_at": None})
        self.conteo, self.settings = (activos, ultima_hora), settings
        self.maximo: str | None = None
        self.error_maximo: Exception | None = None

    async def fetchrow(self, sql, *args):
        if "count(*)" in sql:
            self.sentencias.append("conteo")
            return self.conteo
        if "booking_max_advance_days" in sql:
            if self.error_maximo:
                raise self.error_maximo
            return (self.maximo,)
        if "booking_max_per_hour" in sql:
            return self.settings
        return await super().fetchrow(sql, *args)


LIMITES = limites.LimitesReserva(max_activos_por_cliente=2, max_por_hora=3, anticipacion_minutos=30)


async def test_sin_limites_el_staff_no_se_cuenta_ni_se_bloquea_por_cliente():
    conn = ConnConConteos(activos=99, ultima_hora=99)
    assert await repositorio.crear_booking(conn, **DATOS) is not None
    assert "conteo" not in conn.sentencias


async def test_con_limites_toma_lock_de_cliente_y_profesional_cuenta_y_recien_inserta():
    conn = ConnConConteos(activos=1, ultima_hora=2)
    creado = await repositorio.crear_booking(conn, **DATOS, limites=LIMITES, ahora=AHORA)
    assert creado is not None
    assert [s.split()[0] for s in conn.sentencias] == [
        "savepoint",
        "lock",
        "lock",
        "conteo",
        "liberar",
        "insert",
        "release",
    ]


async def test_en_el_tope_de_activos_rechaza_sin_insertar_y_vuelve_al_savepoint():
    conn = ConnConConteos(activos=2)
    with pytest.raises(limites.ReservaRechazada) as error:
        await repositorio.crear_booking(conn, **DATOS, limites=LIMITES, ahora=AHORA)
    assert error.value.motivo == limites.MOTIVO_TOPE_ACTIVOS
    assert "insert" not in conn.sentencias and conn.sentencias[-1].startswith("rollback to savepoint")


async def test_en_el_limite_por_hora_rechaza_sin_insertar():
    conn = ConnConConteos(activos=0, ultima_hora=3)
    with pytest.raises(limites.ReservaRechazada) as error:
        await repositorio.crear_booking(conn, **DATOS, limites=LIMITES, ahora=AHORA)
    assert error.value.motivo == limites.MOTIVO_LIMITE_POR_HORA
    assert "insert" not in conn.sentencias


async def test_un_inicio_dentro_de_la_anticipacion_se_rechaza_y_justo_en_el_borde_se_acepta():
    datos = {**DATOS, "inicio": AHORA + timedelta(minutes=29, seconds=59)}
    with pytest.raises(limites.ReservaRechazada) as error:
        await repositorio.crear_booking(ConnConConteos(), **datos, limites=LIMITES, ahora=AHORA)
    assert error.value.motivo == limites.MOTIVO_ANTICIPACION
    datos["inicio"] = AHORA + timedelta(minutes=30)
    assert await repositorio.crear_booking(ConnConConteos(), **datos, limites=LIMITES, ahora=AHORA) is not None


async def test_los_limites_del_tenant_usan_el_default_donde_la_clave_falta():
    por_defecto = await repositorio.limites_reserva(ConnConConteos(settings=(None, None, None)), uuid.uuid4())
    assert por_defecto == limites.LimitesReserva(5, 3, 30)
    propios = await repositorio.limites_reserva(ConnConConteos(settings=("9", None, "0")), uuid.uuid4())
    assert propios == limites.LimitesReserva(9, 3, 0)


async def test_la_anticipacion_maxima_sale_de_la_lectura_del_dominio_y_cae_al_default():
    conn = ConnConConteos()
    assert (await repositorio.limites_reserva(conn, uuid.uuid4())).anticipacion_maxima_dias == 90
    conn.maximo = "30"
    assert (await repositorio.limites_reserva(conn, uuid.uuid4())).anticipacion_maxima_dias == 30
    conn.maximo = "basura"
    assert (await repositorio.limites_reserva(conn, uuid.uuid4())).anticipacion_maxima_dias == 90


async def test_una_falla_de_la_base_al_leer_la_anticipacion_maxima_sale_como_error_de_dominio_con_su_codigo():
    conn = ConnConConteos()
    conn.error_maximo = TimeoutError()
    with pytest.raises(limites.AnticipacionMaximaNoDisponible) as error:
        await repositorio.limites_reserva(conn, uuid.uuid4())
    assert error.value.codigo == limites.CODIGO_ANTICIPACION_NO_DISPONIBLE


async def test_los_pending_vencidos_liberados_vuelven_en_el_booking_creado():
    liberado = {
        "tenant_id": DATOS["tenant_id"],
        "booking_id": uuid.uuid4(),
        "channel": "telegram",
        "channel_user_id": "99",
        "notify": True,
        "end_customer_id": uuid.uuid4(),
        "starts_at": AHORA + timedelta(days=2),
        "service_name": "Corte",
    }
    conn = ConnFalsa(fila={"id": uuid.uuid4(), "status": "confirmed", "pending_expires_at": None})
    conn.liberados = [liberado]
    creado = await repositorio.crear_booking(conn, **DATOS)
    (lib,) = creado.liberados
    assert (lib.booking_id, lib.notify, lib.channel_user_id) == (liberado["booking_id"], True, "99")
    assert (lib.starts_at, lib.service_name) == (liberado["starts_at"], "Corte")
    # se libera dentro del savepoint y antes del insert
    assert conn.sentencias.index("liberar") < conn.sentencias.index("insert")


async def test_un_choque_descarta_los_liberados_porque_el_savepoint_se_revierte():
    conn = ConnFalsa(error=ErrorPg("23P01"))
    assert await repositorio.crear_booking(conn, **DATOS) is None
    assert conn.sentencias[-1].startswith("rollback to savepoint")
