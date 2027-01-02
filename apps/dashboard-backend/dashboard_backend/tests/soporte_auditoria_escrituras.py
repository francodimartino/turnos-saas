"""Qué audita cada ruta que escribe del panel: un caso por ruta, o una excepción con su motivo.

Las rutas salen de la app (`rutas_que_escriben`): una nueva sin caso ni excepción hace fallar
`test_auditoria_escrituras_unitario.py`. Los casos se ejecutan en `test_auditoria_escrituras_integracion.py`, sobre
el escenario de `soporte_multi_negocio` (una cuenta, `ella`, en los negocios A y B) con B como negocio activo.

Cada caso prepara lo que necesita (lo que se audite ahí no cuenta: la foto del `audit_log` se toma después) y devuelve
el pedido a medir. Supabase Auth, la Auth Admin API, Google, Storage y el correo van simulados. Datos ficticios.
"""

import io
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
from PIL import Image
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_negocio import ZONA_HORARIA

from dashboard_backend.tests.soporte import ORIGEN, SUPABASE_URL, http, sesion_json
from dashboard_backend.tests.soporte_cuenta_email import AuthAdminSimulado as AuthAdminCambioEmail
from dashboard_backend.tests.soporte_cuenta_email import CorreoSimulado as CorreoCuenta
from dashboard_backend.tests.soporte_multi_negocio import INICIO_TURNO, Panel

METODOS_QUE_ESCRIBEN = frozenset({"post", "put", "patch", "delete"})
CLAVE_ACTUAL = "Zorzal-violeta-87-trineo"
CLAVE_NUEVA = "Magnolia-cobre-42-farol"
# Texto libre de la cancelación en bloque: solo puede quedar en la clave `motivo` de su fila de resumen.
MOTIVO_CANCELACION = "El local no abre ese día"
FACTOR_NUEVO = "7f7f7f7f-0000-4000-8000-000000000001"


def rutas_que_escriben(app) -> set[tuple[str, str]]:
    """(método, plantilla) de cada ruta publicada por la app que escribe. Sale de la app, no de una lista a mano."""
    return {
        (metodo.upper(), ruta)
        for ruta, operaciones in app.openapi()["paths"].items()
        for metodo in operaciones
        if metodo in METODOS_QUE_ESCRIBEN
    }


def coincide(plantilla: str, ruta: str) -> bool:
    return re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", plantilla), ruta) is not None


Envio = Callable[[], Awaitable[httpx.Response]]


@dataclass(frozen=True)
class Caso:
    """`acciones`: las filas que el pedido tiene que dejar en cada negocio de `destinos` (y en ningún otro)."""

    preparar: Callable[["Escritura"], Awaitable[Envio]]
    acciones: tuple[str, ...]
    destinos: str


# Sin fila de auditoría a propósito, con su motivo.
EXCEPCIONES: dict[tuple[str, str], str] = {
    ("POST", "/auth/recuperar"): (
        "Sin sesión y sin escribir en la base: solo le pide a Supabase Auth el email de recuperación, y responde igual "
        "exista o no la cuenta. El cambio de contraseña se audita al confirmarlo."
    ),
    ("POST", "/profesionales/{professional_id}/calendar/conexion"): (
        "No escribe nada: arma la URL de consentimiento de Google. La conexión se audita cuando se guarda, en "
        "`POST /calendar/callback`."
    ),
}

CASOS: dict[tuple[str, str], Caso] = {}


def caso(metodo: str, plantilla: str, *acciones: str, destinos: str = "b"):
    def registrar(preparar):
        assert (metodo, plantilla) not in CASOS, f"caso repetido: {metodo} {plantilla}"
        CASOS[(metodo, plantilla)] = Caso(preparar, acciones, destinos)
        return preparar

    return registrar


def _png() -> bytes:
    salida = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 120, 200)).save(salida, format="PNG")
    return salida.getvalue()


def _storage(pedido: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[] if "/object/list/" in pedido.url.path else {})


class _Registro:
    """ASGI: anota el método y la ruta de cada pedido, para comprobar que un caso llama a la ruta que dice."""

    def __init__(self, app, pedidos: list[tuple[str, str]]):
        self.app, self.pedidos = app, pedidos

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.pedidos.append((scope["method"], scope["path"]))
        await self.app(scope, receive, send)


class Escritura:
    """El panel de la app real más lo que un caso necesita para preparar y mandar su pedido."""

    def __init__(self, panel: Panel):
        self.panel = panel
        self.db = panel.db
        self.escenario = panel.escenario
        self.tenant = panel.escenario["b"]
        self.datos = panel.escenario["datos"]["b"]
        self.staff_b = panel.escenario["fila"]["staff_b"]
        self.sufijo = panel.escenario["sufijo"]
        self.pedidos: list[tuple[str, str]] = []
        self._abiertos: list[httpx.AsyncClient] = []
        panel.app.add_middleware(_Registro, pedidos=self.pedidos)
        panel.app.state.almacenamiento = ClienteAlmacenamiento(
            SUPABASE_URL, "clave-de-prueba", http=httpx.AsyncClient(transport=httpx.MockTransport(_storage))
        )

    async def cerrar(self) -> None:
        for cliente in self._abiertos:
            await cliente.aclose()

    # --- pedidos ---------------------------------------------------------------------------------------------------

    def en_b(self, metodo: str, ruta: str, **opciones) -> Envio:
        return lambda: self.panel.pedir(metodo, ruta, "ella", "b", **opciones)

    async def antes(self, metodo: str, ruta: str, **opciones) -> dict:
        """Un pedido de preparación en B, por la misma app."""
        r = await self.panel.pedir(metodo, ruta, "ella", "b", **opciones)
        assert r.is_success, (metodo, ruta, r.text)
        return r.json() if r.content else {}

    def sin_sesion(self, ruta: str, cuerpo: dict) -> Envio:
        async def enviar():
            async with http(self.panel.app) as c:
                return await c.post(ruta, json=cuerpo, headers=self.cabeceras())

        return enviar

    def cabeceras(self) -> dict[str, str]:
        return {"Origin": ORIGEN, "X-Negocio-Id": str(self.tenant)}

    async def navegador_con_sesion(self) -> tuple[httpx.AsyncClient, dict]:
        """Un navegador que pasó el login y el segundo factor: tiene las cookies de refresco y de actividad."""
        tokens = await self.panel.simular_login("ella")
        cliente = http(self.panel.app)
        self._abiertos.append(cliente)
        r = await cliente.post("/auth/login", json=self.credenciales(), headers=self.cabeceras())
        assert r.status_code == 200, r.text
        r = await cliente.post(
            "/auth/mfa/verificar", json={"factor_id": tokens["factor"], "codigo": "123456"}, headers=self.cabeceras()
        )
        assert r.status_code == 200, r.text
        return cliente, tokens

    def credenciales(self) -> dict[str, str]:
        return {"email": self.escenario["correo"]["ella"], "password": CLAVE_ACTUAL}

    def usuario_de_supabase(self, factores: tuple = ()) -> None:
        cuerpo = {
            "id": str(self.escenario["cuenta"]["ella"]),
            "email": self.escenario["correo"]["ella"],
            "factors": [dict(f) for f in factores],
        }
        self.panel.supabase.responder("GET", "/auth/v1/user", 200, cuerpo)
        self.panel.supabase.responder("PUT", "/auth/v1/user", 200, cuerpo)
        self.panel.supabase.responder("POST", "/auth/v1/logout", 204)

    # --- datos de B ------------------------------------------------------------------------------------------------

    async def turno(self, estado: str, *, horas: int = 3) -> uuid.UUID:
        """Otro turno futuro del cliente y del profesional de B, sin evento de Calendar."""
        inicio = INICIO_TURNO + timedelta(hours=horas)
        return await self.db.fetchval(
            "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, pending_expires_at) values ($1, $2, $3, $4, tstzrange($5, $6), $7, "
            "case when $7 = 'pending' then now() + interval '1 day' end) returning id",
            self.tenant,
            self.datos["cliente"],
            self.datos["servicio"],
            self.datos["profesional"],
            inicio,
            inicio + timedelta(minutes=30),
            estado,
        )

    async def turno_con_cambio_pendiente(self) -> uuid.UUID:
        turno = await self.turno("confirmed")
        propuesto = INICIO_TURNO + timedelta(hours=6)
        await self.db.execute(
            "update public.bookings set starts_at_propuesto = $2, ends_at_propuesto = $3, "
            "cambio_pendiente_expira_at = now() + interval '1 day' where id = $1",
            turno,
            propuesto,
            propuesto + timedelta(minutes=30),
        )
        return turno

    async def ofrecer_el_servicio(self) -> None:
        await self.antes(
            "PUT",
            f"/profesionales/{self.datos['profesional']}/servicios/{self.datos['servicio']}",
            json={"confirmation_mode": "auto"},
        )

    async def cliente_nuevo(self, telefono: str, **campos) -> str:
        cuerpo = {"phone": telefono, "name": f"Ficha {self.sufijo}", **campos}
        return (await self.antes("POST", "/clientes", json=cuerpo))["id"]

    async def servicio_nuevo(self) -> str:
        cuerpo = {"name": f"Extra {self.sufijo}", "duration_minutes": 30, "price": 100}
        return (await self.antes("POST", "/servicios", json=cuerpo))["id"]

    async def regla_nueva(self) -> str:
        return (await self.antes("POST", "/reglas-disponibilidad", json=self.regla()))["id"]

    def regla(self) -> dict:
        return {
            "professional_id": str(self.datos["profesional"]),
            "day_of_week": 1,
            "start_time": "09:00",
            "end_time": "12:00",
        }

    async def bloqueo_nuevo(self) -> str:
        return (await self.antes("POST", "/bloqueos-disponibilidad", json=self.bloqueo()))["id"]

    def bloqueo(self) -> dict:
        return {
            "professional_id": str(self.datos["profesional"]),
            "start_at": "2030-02-01T12:00:00Z",
            "end_at": "2030-02-01T13:00:00Z",
        }

    async def state_de_calendar(self) -> str:
        url = (await self.antes("POST", f"/profesionales/{self.datos['profesional']}/calendar/conexion"))["url"]
        return parse_qs(urlsplit(url).query)["state"][0]


# --- ingreso y sesión ---------------------------------------------------------------------------------------------


@caso("POST", "/auth/login", "auth_login_succeeded")
async def _login(e: Escritura) -> Envio:
    await e.panel.simular_login("ella")
    return e.sin_sesion("/auth/login", e.credenciales())


@caso("POST", "/auth/mfa/enrolar", "auth_mfa_enrolled")
async def _enrolar(e: Escritura) -> Envio:
    e.usuario_de_supabase()
    totp = {"qr_code": "<svg/>", "secret": "secreto-de-prueba", "uri": "otpauth://totp/prueba"}
    e.panel.supabase.responder("POST", "/auth/v1/factors", 200, {"id": FACTOR_NUEVO, "totp": totp})
    return lambda: e.panel.pedir("POST", "/auth/mfa/enrolar", "ella", "b", aal="aal1")


@caso("POST", "/auth/mfa/verificar", "auth_mfa_verified")
async def _verificar(e: Escritura) -> Envio:
    tokens = await e.panel.simular_login("ella")
    cuerpo = {"factor_id": tokens["factor"], "codigo": "123456"}
    return lambda: e.panel.pedir("POST", "/auth/mfa/verificar", "ella", "b", aal="aal1", json=cuerpo)


@caso("POST", "/auth/refrescar", "auth_session_refreshed")
async def _refrescar(e: Escritura) -> Envio:
    cliente, tokens = await e.navegador_con_sesion()
    e.panel.supabase.responder("POST", "/auth/v1/token", 200, sesion_json(access=tokens["aal2"]))
    return lambda: cliente.post("/auth/refrescar", headers=e.cabeceras())


@caso("POST", "/auth/logout", "auth_logged_out")
async def _logout(e: Escritura) -> Envio:
    cliente, _ = await e.navegador_con_sesion()
    return lambda: cliente.post("/auth/logout", headers=e.cabeceras())


@caso("POST", "/auth/invitacion/aceptar", "auth_invitation_accepted")
async def _aceptar_por_enlace(e: Escritura) -> Envio:
    access = await e.panel.token_de("ella", aal="aal1")
    e.usuario_de_supabase()
    e.panel.supabase.responder("POST", "/auth/v1/verify", 200, sesion_json(access=access))
    return e.sin_sesion("/auth/invitacion/aceptar", {"token_hash": "enlace-de-prueba", "password": CLAVE_NUEVA})


@caso("POST", "/auth/invitaciones/{tenant_user_id}/aceptar", "staff_invitation_accepted", destinos="c")
async def _aceptar_pendiente(e: Escritura) -> Envio:
    # El negocio de esta escritura es el de la invitación (C), que todavía no es un negocio de `ella`.
    invitacion = await e.db.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, display_name) "
        "values ($1, $2, false, $3) returning id",
        e.escenario["c"],
        e.escenario["cuenta"]["ella"],
        f"Ella en Gama {e.sufijo}",
    )
    return lambda: e.panel.pedir("POST", f"/auth/invitaciones/{invitacion}/aceptar", "ella")


@caso("POST", "/auth/negocios/{tenant_id}/entrar", "auth_negocio_seleccionado")
async def _entrar(e: Escritura) -> Envio:
    return e.en_b("POST", f"/auth/negocios/{e.tenant}/entrar")


# --- la cuenta: estos cambios valen para todos sus negocios y quedan en cada uno (`auditoria_auth`) ---------------


@caso("POST", "/auth/recuperar/confirmar", "auth_password_recovered", destinos="ab")
async def _recuperar(e: Escritura) -> Envio:
    access = await e.panel.token_de("ella")
    e.usuario_de_supabase()
    e.panel.supabase.responder("POST", "/auth/v1/verify", 200, sesion_json(access=access))
    return e.sin_sesion("/auth/recuperar/confirmar", {"token_hash": "enlace-de-prueba", "password": CLAVE_NUEVA})


@caso("POST", "/cuenta/contrasena", "auth_password_changed", destinos="ab")
async def _contrasena(e: Escritura) -> Envio:
    e.usuario_de_supabase()
    e.panel.supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
    return e.en_b(
        "POST", "/cuenta/contrasena", json={"contrasena_actual": CLAVE_ACTUAL, "contrasena_nueva": CLAVE_NUEVA}
    )


def _preparar_cambio_de_email(e: Escritura) -> tuple[CorreoCuenta, str]:
    correo = e.panel.app.state.cliente_email = CorreoCuenta()
    e.usuario_de_supabase()
    e.panel.supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
    return correo, f"ella.nueva.{e.sufijo}@prueba.invalid"


@caso("POST", "/cuenta/email", "auth_email_change_requested")
async def _pedir_email(e: Escritura) -> Envio:
    _, nuevo = _preparar_cambio_de_email(e)
    return e.en_b("POST", "/cuenta/email", json={"email_nuevo": nuevo, "contrasena_actual": CLAVE_ACTUAL})


@caso("POST", "/cuenta/email/confirmar", "auth_email_changed", destinos="ab")
async def _confirmar_email(e: Escritura) -> Envio:
    correo, nuevo = _preparar_cambio_de_email(e)
    e.panel.app.state.cliente_admin = AuthAdminCambioEmail()
    await e.antes("POST", "/cuenta/email", json={"email_nuevo": nuevo, "contrasena_actual": CLAVE_ACTUAL})
    return e.en_b("POST", "/cuenta/email/confirmar", json={"token": correo.token_enviado_a(nuevo)})


# --- equipo y local -----------------------------------------------------------------------------------------------


@caso("POST", "/staff/invitaciones", "staff_invited")
async def _invitar(e: Escritura) -> Envio:
    cuerpo = {
        "email": f"nueva.{e.sufijo}@prueba.invalid",
        "nombre": f"Nueva Reservada {e.sufijo}",
        "permission_keys": ["view_bookings"],
    }
    return e.en_b("POST", "/staff/invitaciones", json=cuerpo)


@caso("PUT", "/staff/{staff_id}/permisos", "staff_permissions_changed")
async def _permisos(e: Escritura) -> Envio:
    cuerpo = {"permission_keys": ["approve_bookings", "view_bookings"]}
    return e.en_b("PUT", f"/staff/{e.staff_b}/permisos", json=cuerpo)


@caso("PUT", "/staff/{staff_id}/owner", "staff_owner_granted")
async def _owner(e: Escritura) -> Envio:
    return e.en_b("PUT", f"/staff/{e.staff_b}/owner", json={"is_owner": True})


@caso("POST", "/staff/{staff_id}/desactivar", "staff_deactivated")
async def _desactivar(e: Escritura) -> Envio:
    return e.en_b("POST", f"/staff/{e.staff_b}/desactivar")


@caso("POST", "/staff/{staff_id}/reactivar", "staff_reactivated")
async def _reactivar(e: Escritura) -> Envio:
    await e.antes("POST", f"/staff/{e.staff_b}/desactivar")
    return e.en_b("POST", f"/staff/{e.staff_b}/reactivar")


@caso("PUT", "/local/avisos", "avisos_negocio_updated")
async def _avisos(e: Escritura) -> Envio:
    cambios = [{"staff_id": str(e.staff_b), "recibe_avisos": True, "canal_email": True}]
    return e.en_b("PUT", "/local/avisos", json={"cambios": cambios})


@caso("PATCH", "/local/settings", "settings_updated")
async def _settings(e: Escritura) -> Envio:
    return e.en_b("PATCH", "/local/settings", json={"settings": {"booking_approval_timeout_hours": 12}})


@caso("PATCH", "/local/apariencia", "settings_updated")
async def _apariencia(e: Escritura) -> Envio:
    return e.en_b("PATCH", "/local/apariencia", json={"color_principal": "#112233"})


@caso("POST", "/local/logo", "settings_updated")
async def _subir_logo(e: Escritura) -> Envio:
    token = await e.panel.token_de("ella")

    async def enviar():
        cabeceras = {**e.cabeceras(), "Cookie": f"__Host-dash_acceso={token}", "Content-Type": "image/png"}
        async with http(e.panel.app) as c:
            return await c.post("/local/logo", content=_png(), headers=cabeceras)

    return enviar


@caso("DELETE", "/local/logo", "settings_updated")
async def _borrar_logo(e: Escritura) -> Envio:
    return e.en_b("DELETE", "/local/logo")


# --- catálogo y disponibilidad ------------------------------------------------------------------------------------


@caso("POST", "/servicios", "service_created")
async def _crear_servicio(e: Escritura) -> Envio:
    cuerpo = {"name": f"Color {e.sufijo}", "duration_minutes": 30, "price": 100}
    return e.en_b("POST", "/servicios", json=cuerpo)


@caso("PATCH", "/servicios/{servicio_id}", "service_updated")
async def _modificar_servicio(e: Escritura) -> Envio:
    return e.en_b("PATCH", f"/servicios/{e.datos['servicio']}", json={"price": 250})


@caso("DELETE", "/servicios/{servicio_id}", "service_deleted")
async def _borrar_servicio(e: Escritura) -> Envio:
    return e.en_b("DELETE", f"/servicios/{await e.servicio_nuevo()}")


@caso("POST", "/profesionales", "professional_created")
async def _crear_profesional(e: Escritura) -> Envio:
    return e.en_b("POST", "/profesionales", json={"name": f"Ayudante {e.sufijo}"})


@caso("PATCH", "/profesionales/{profesional_id}", "professional_updated")
async def _modificar_profesional(e: Escritura) -> Envio:
    return e.en_b("PATCH", f"/profesionales/{e.datos['profesional']}", json={"name": f"Otro nombre {e.sufijo}"})


@caso("DELETE", "/profesionales/{profesional_id}", "professional_deleted")
async def _borrar_profesional(e: Escritura) -> Envio:
    nuevo = await e.antes("POST", "/profesionales", json={"name": f"Temporal {e.sufijo}"})
    return e.en_b("DELETE", f"/profesionales/{nuevo['id']}")


@caso("PUT", "/profesionales/{profesional_id}/servicios/{servicio_id}", "professional_service_assigned")
async def _asignar(e: Escritura) -> Envio:
    ruta = f"/profesionales/{e.datos['profesional']}/servicios/{e.datos['servicio']}"
    return e.en_b("PUT", ruta, json={"confirmation_mode": "auto"})


@caso("DELETE", "/profesionales/{profesional_id}/servicios/{servicio_id}", "professional_service_removed")
async def _quitar(e: Escritura) -> Envio:
    await e.ofrecer_el_servicio()
    return e.en_b("DELETE", f"/profesionales/{e.datos['profesional']}/servicios/{e.datos['servicio']}")


@caso("POST", "/reglas-disponibilidad", "availability_rule_created")
async def _crear_regla(e: Escritura) -> Envio:
    return e.en_b("POST", "/reglas-disponibilidad", json=e.regla())


@caso("PATCH", "/reglas-disponibilidad/{regla_id}", "availability_rule_updated")
async def _modificar_regla(e: Escritura) -> Envio:
    return e.en_b("PATCH", f"/reglas-disponibilidad/{await e.regla_nueva()}", json={"end_time": "13:00"})


@caso("DELETE", "/reglas-disponibilidad/{regla_id}", "availability_rule_deleted")
async def _borrar_regla(e: Escritura) -> Envio:
    return e.en_b("DELETE", f"/reglas-disponibilidad/{await e.regla_nueva()}")


@caso("POST", "/bloqueos-disponibilidad", "availability_block_created")
async def _crear_bloqueo(e: Escritura) -> Envio:
    return e.en_b("POST", "/bloqueos-disponibilidad", json=e.bloqueo())


@caso("PATCH", "/bloqueos-disponibilidad/{bloqueo_id}", "availability_block_updated")
async def _modificar_bloqueo(e: Escritura) -> Envio:
    ruta = f"/bloqueos-disponibilidad/{await e.bloqueo_nuevo()}"
    return e.en_b("PATCH", ruta, json={"end_at": "2030-02-01T14:00:00Z"})


@caso("DELETE", "/bloqueos-disponibilidad/{bloqueo_id}", "availability_block_deleted")
async def _borrar_bloqueo(e: Escritura) -> Envio:
    return e.en_b("DELETE", f"/bloqueos-disponibilidad/{await e.bloqueo_nuevo()}")


# --- lista de espera ----------------------------------------------------------------------------------------------


@caso("DELETE", "/lista-espera/{pedido_id}", "waitlist_entry_cancelled")
async def _baja_de_pedido(e: Escritura) -> Envio:
    # Los pedidos los crea la web de reservas: acá se siembra directo.
    pedido = await e.db.fetchval(
        "insert into public.lista_espera (end_customer_id, service_id, dia, franja) "
        "values ($1, $2, $3, 'cualquiera') returning id",
        e.datos["cliente"],
        e.datos["servicio"],
        INICIO_TURNO.date(),
    )
    return e.en_b("DELETE", f"/lista-espera/{pedido}")


# --- mensajes a mano ----------------------------------------------------------------------------------------------


def _turno_de_los_mensajes(e: Escritura):
    return {"booking_id": str(e.datos["turno"])}


@caso("POST", "/mensajes/borradores/recordatorio", "manual_message_drafted")
async def _borrador_de_recordatorio(e: Escritura) -> Envio:
    return e.en_b("POST", "/mensajes/borradores/recordatorio", json=_turno_de_los_mensajes(e))


@caso("POST", "/mensajes/borradores/cambio", "manual_message_drafted")
async def _borrador_de_cambio(e: Escritura) -> Envio:
    return e.en_b("POST", "/mensajes/borradores/cambio", json=_turno_de_los_mensajes(e))


@caso("POST", "/mensajes/borradores/recuperacion", "manual_message_drafted")
async def _borrador_de_recuperacion(e: Escritura) -> Envio:
    return e.en_b("POST", "/mensajes/borradores/recuperacion", json={"end_customer_id": str(e.datos["cliente"])})


@caso("POST", "/mensajes/borradores/hueco", "manual_message_drafted")
async def _borrador_de_hueco(e: Escritura) -> Envio:
    # Un día cercano (dentro de la anticipación máxima) con atención y alguien en espera; los pedidos los crea la web.
    dia = datetime.now(ZONA_HORARIA).date() + timedelta(days=10)
    await e.ofrecer_el_servicio()
    await e.antes(
        "POST",
        "/reglas-disponibilidad",
        json={**e.regla(), "day_of_week": (dia.weekday() + 1) % 7},
    )
    await e.db.execute(
        "insert into public.lista_espera (end_customer_id, service_id, dia, franja) values ($1, $2, $3, 'cualquiera')",
        e.datos["cliente"],
        e.datos["servicio"],
        dia,
    )
    cuerpo = {
        "professional_id": str(e.datos["profesional"]),
        "start_at": datetime.combine(dia, time(9), tzinfo=ZONA_HORARIA).isoformat(),
        "end_at": datetime.combine(dia, time(12), tzinfo=ZONA_HORARIA).isoformat(),
    }
    return e.en_b("POST", "/mensajes/borradores/hueco", json=cuerpo)


@caso("POST", "/mensajes/envios", "manual_message_confirmed")
async def _confirmar_envio(e: Escritura) -> Envio:
    cuerpo = {"tipo": "recordatorio", **_turno_de_los_mensajes(e)}
    return e.en_b("POST", "/mensajes/envios", json=cuerpo, headers={"Idempotency-Key": str(uuid.uuid4())})


# --- Google Calendar ----------------------------------------------------------------------------------------------


@caso("POST", "/calendar/callback", "connect_google_calendar")
async def _conectar_calendar(e: Escritura) -> Envio:
    return e.en_b("POST", "/calendar/callback", json={"code": "codigo", "state": await e.state_de_calendar()})


@caso("DELETE", "/profesionales/{professional_id}/calendar", "disconnect_google_calendar")
async def _desconectar_calendar(e: Escritura) -> Envio:
    await e.antes("POST", "/calendar/callback", json={"code": "codigo", "state": await e.state_de_calendar()})
    return e.en_b("DELETE", f"/profesionales/{e.datos['profesional']}/calendar")


# --- clientes -----------------------------------------------------------------------------------------------------


@caso("POST", "/clientes", "customer_created")
async def _alta_cliente(e: Escritura) -> Envio:
    return e.en_b("POST", "/clientes", json={"phone": "+5491155550199", "name": f"Nuevo {e.sufijo}"})


@caso("PATCH", "/clientes/{cliente_id}", "customer_updated")
async def _editar_cliente(e: Escritura) -> Envio:
    return e.en_b("PATCH", f"/clientes/{e.datos['cliente']}", json={"name": f"Corregido {e.sufijo}"})


# La ficha absorbida se anonimiza dentro de la unión, y la base deja las dos filas.
@caso("POST", "/clientes/{cliente_id}/unir", "customers_merged", "anonymize_end_customer")
async def _unir_clientes(e: Escritura) -> Envio:
    queda = await e.cliente_nuevo("+5491155550201")
    absorbida = await e.cliente_nuevo("+5491155550202")
    return e.en_b("POST", f"/clientes/{queda}/unir", json={"absorber_id": absorbida, "email_mostrado": None})


@caso("POST", "/clientes/{cliente_id}/telefono/confirmar", "customer_phone_confirmed")
async def _confirmar_telefono(e: Escritura) -> Envio:
    ficha = await e.cliente_nuevo("+5491155550204")
    # Como si el número se hubiera escrito en la web: lo que carga el panel ya nace comprobado.
    await e.db.execute("update public.end_customers set telefono_confiable = false where id = $1::uuid", ficha)
    return e.en_b("POST", f"/clientes/{ficha}/telefono/confirmar", json={"telefono": "+5491155550204"})


@caso("POST", "/clientes/{cliente_id}/anonimizar", "anonymize_end_customer")
async def _anonimizar_cliente(e: Escritura) -> Envio:
    ficha = await e.cliente_nuevo("+5491155550203")
    return e.en_b("POST", f"/clientes/{ficha}/anonimizar")


# --- turnos -------------------------------------------------------------------------------------------------------


@caso("POST", "/turnos", "booking_created")
async def _crear_turno(e: Escritura) -> Envio:
    await e.ofrecer_el_servicio()
    cuerpo = {
        "end_customer_id": str(e.datos["cliente"]),
        "service_id": str(e.datos["servicio"]),
        "professional_id": str(e.datos["profesional"]),
        "start_at": (INICIO_TURNO + timedelta(hours=5)).isoformat(),
    }
    return e.en_b("POST", "/turnos", json=cuerpo)


@caso("POST", "/turnos/{turno_id}/enlace/anular", "booking_link_revoked")
async def _anular_enlace(e: Escritura) -> Envio:
    await e.antes("POST", "/mensajes/borradores/cambio", json=_turno_de_los_mensajes(e))
    return e.en_b("POST", f"/turnos/{e.datos['turno']}/enlace/anular")


@caso("POST", "/turnos/{turno_id}/aprobar", "booking_approved")
async def _aprobar(e: Escritura) -> Envio:
    return e.en_b("POST", f"/turnos/{await e.turno('pending')}/aprobar")


@caso("POST", "/turnos/{turno_id}/rechazar", "booking_rejected")
async def _rechazar(e: Escritura) -> Envio:
    ruta = f"/turnos/{await e.turno('pending')}/rechazar"
    return e.en_b("POST", ruta, json={"motivo": "Ese día no atendemos"})


@caso("POST", "/turnos/{turno_id}/cambio/aprobar", "booking_change_approved")
async def _aprobar_cambio(e: Escritura) -> Envio:
    return e.en_b("POST", f"/turnos/{await e.turno_con_cambio_pendiente()}/cambio/aprobar")


@caso("POST", "/turnos/{turno_id}/cambio/rechazar", "booking_change_rejected")
async def _rechazar_cambio(e: Escritura) -> Envio:
    return e.en_b("POST", f"/turnos/{await e.turno_con_cambio_pendiente()}/cambio/rechazar")


@caso("POST", "/turnos/{turno_id}/cancelar", "booking_cancelled")
async def _cancelar(e: Escritura) -> Envio:
    return e.en_b("POST", f"/turnos/{await e.turno('confirmed')}/cancelar")


@caso("POST", "/turnos/cancelar-por-email", "booking_cancelled", "bookings_cancelled_in_bulk")
async def _cancelar_por_email(e: Escritura) -> Envio:
    email = f"cliente.{e.sufijo}@prueba.invalid"
    ficha = await e.cliente_nuevo("+5491155550204", email=email)
    turno = await e.turno("confirmed")
    await e.db.execute("update public.bookings set end_customer_id = $2 where id = $1", turno, uuid.UUID(ficha))
    cuerpo = {"email": email, "confirmar": True, "cantidad_esperada": 1, "motivo": MOTIVO_CANCELACION}
    return e.en_b("POST", "/turnos/cancelar-por-email", json=cuerpo)


@caso("POST", "/turnos/{turno_id}/completar", "booking_completed")
async def _completar(e: Escritura) -> Envio:
    return e.en_b("POST", f"/turnos/{await e.turno('confirmed')}/completar")


@caso("POST", "/turnos/{turno_id}/mover", "booking_moved")
async def _mover(e: Escritura) -> Envio:
    cuerpo = {"start_at": (INICIO_TURNO + timedelta(hours=7)).isoformat()}
    return e.en_b("POST", f"/turnos/{await e.turno('confirmed')}/mover", json=cuerpo)


@caso("POST", "/profesionales/{profesional_id}/turnos-futuros/pasar", "booking_reassigned")
async def _pasar_turnos(e: Escritura) -> Envio:
    otra = (await e.antes("POST", "/profesionales", json={"name": f"Otra {e.sufijo}"}))["id"]
    await e.antes("PUT", f"/profesionales/{otra}/servicios/{e.datos['servicio']}", json={"confirmation_mode": "auto"})
    for dia in range(7):
        regla = {"professional_id": otra, "day_of_week": dia, "start_time": "00:00", "end_time": "23:59"}
        await e.antes("POST", "/reglas-disponibilidad", json=regla)
    asignaciones = [{"turno_id": str(await e.turno("confirmed")), "profesional_id": otra}]
    ruta = f"/profesionales/{e.datos['profesional']}/turnos-futuros/pasar"
    return e.en_b("POST", ruta, json={"asignaciones": asignaciones})


@caso("POST", "/packs", "booking_pack_granted")
async def _asignar_pack(e: Escritura) -> Envio:
    cuerpo = {
        "end_customer_id": str(e.datos["cliente"]),
        "service_id": str(e.datos["servicio"]),
        "total_sessions": 4,
    }
    return e.en_b("POST", "/packs", json=cuerpo)
