"""El cliente mueve o cancela en el mismo instante que el negocio pasa su turno a otra persona: vale la vigente."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from turnos_queries.bloqueo import SQL_BLOQUEAR_PROFESIONAL

from turnos_dominio import cambios, mover

ANTES, AHORA_ATIENDE, TENANT, TURNO = (uuid.UUID(int=n) for n in range(1, 5))
INICIO = datetime(2038, 1, 5, 18, tzinfo=timezone.utc)  # noqa: UP017


def test_se_toma_el_candado_de_la_persona_vigente_y_se_relee_la_modalidad():
    candados = []
    lecturas = [
        {"professional_id": ANTES, "modo": "auto"},
        # tras esperar el candado: el turno ya es de otra persona y el join de la modalidad no calzó
        {"professional_id": AHORA_ATIENDE, "modo": "approval"},
        {"professional_id": AHORA_ATIENDE, "modo": "auto"},
    ]

    class Conn:
        async def fetchrow(self, sql, *args):
            return lecturas.pop(0)

        async def execute(self, sql, *args):
            assert sql == SQL_BLOQUEAR_PROFESIONAL
            candados.append(args[1])

    fila = asyncio.run(cambios._cargar_bloqueado(Conn(), TENANT, TURNO, None))

    assert fila == {"professional_id": AHORA_ATIENDE, "modo": "auto"}
    assert candados == [str(ANTES), str(AHORA_ATIENDE)]


def test_mover_revalida_contra_la_agenda_de_la_persona_vigente(monkeypatch):
    revisado = []
    lecturas = [ANTES, AHORA_ATIENDE]

    async def para_mover(*args):
        return {
            "professional_id": lecturas.pop(0),
            "service_id": uuid.uuid4(),
            "inicio": INICIO,
            "fin": INICIO + timedelta(minutes=30),
        }

    async def mover_turno_cliente(conn, **datos):
        return "movido"

    async def anticipacion(*args):
        return 0

    async def horario_libre(conn, *, profesional_id, **datos):
        revisado.append(profesional_id)
        return True

    class Conn:
        async def execute(self, sql, *args):
            return None

    monkeypatch.setattr(mover, "_turno_para_mover", para_mover)
    monkeypatch.setattr(mover, "mover_turno_cliente", mover_turno_cliente)
    monkeypatch.setattr(mover, "anticipacion_minima_minutos", anticipacion)
    monkeypatch.setattr(mover, "horario_libre", horario_libre)

    asyncio.run(
        mover.mover_revalidando(
            Conn(),
            tenant_id=TENANT,
            end_customer_id=uuid.uuid4(),
            booking_id=TURNO,
            nuevo_inicio=INICIO + timedelta(hours=1),
            canal="web",
        )
    )

    assert revisado == [AHORA_ATIENDE]
