"""Las rutas de pasar turnos: la misma `Idempotency-Key` no mueve ni avisa dos veces, y piden los dos permisos."""

import uuid

import pytest

from dashboard_backend import reasignacion as r
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_turnos import app_turnos
from dashboard_backend.tests.test_idempotencia_unitario import ConnTurnosIdem, _h


async def test_la_misma_clave_devuelve_lo_mismo_sin_volver_a_pasar_ni_avisar(monkeypatch):
    persona, turno, destino = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pases, cierres = [], []

    async def pasar(conn, sesion, profesional, asignaciones):
        pases.append(asignaciones)
        return [], [{"turno_id": turno, "motivo": "ocupado"}], 1

    async def cerrar(*args):
        cierres.append(args)
        return []

    monkeypatch.setattr(r, "pasar", pasar)
    monkeypatch.setattr(r, "cerrar_pasados", cerrar)
    app, _, _, _ = app_turnos(conn=ConnTurnosIdem())
    ruta = f"/profesionales/{persona}/turnos-futuros/pasar"
    cuerpo = {"asignaciones": [{"turno_id": str(turno), "profesional_id": str(destino)}]}

    primera = await http(app).post(ruta, json=cuerpo, headers=_h())
    segunda = await http(app).post(ruta, json=cuerpo, headers=_h())
    otro = await http(app).post(f"/profesionales/{destino}/turnos-futuros/pasar", json=cuerpo, headers=_h())

    assert primera.status_code == segunda.status_code == 200, segunda.text
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert len(pases) == len(cierres) == 1
    assert otro.status_code == 409 and otro.json()["detail"]["codigo"] == "clave_reutilizada"


@pytest.mark.parametrize("unico", ["view_bookings", "approve_bookings"])
async def test_con_uno_solo_de_los_dos_permisos_no_se_lista_ni_se_pasa(unico):
    class Conn(ConnTurnosIdem):
        async def fetchrow(self, sql, *args):
            if "tenant_user_permissions" in sql:
                return {**self.estado_staff, "tiene": getattr(args[2], "value", args[2]) == unico}
            return await super().fetchrow(sql, *args)

    app, _, _, _ = app_turnos(conn=Conn())
    base = f"/profesionales/{uuid.uuid4()}/turnos-futuros"
    cuerpo = {"asignaciones": [{"turno_id": str(uuid.uuid4()), "profesional_id": str(uuid.uuid4())}]}

    listar = await http(app).get(base, headers=_h(None))
    pasar = await http(app).post(f"{base}/pasar", json=cuerpo, headers=_h(None))

    assert (listar.status_code, pasar.status_code) == (403, 403), (listar.text, pasar.text)
