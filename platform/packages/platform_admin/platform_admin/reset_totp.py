"""Reset del TOTP de un owner desde el panel admin (ARCHITECTURE.md §3.6).

Un owner que perdió su autenticador no puede entrar: `aal2` es obligatorio. Franco le borra el factor TOTP y, en su
próximo login, el owner vuelve a enrolar uno nuevo. Esto reabre una cuenta: quien lo ejecuta debe haber verificado la
identidad del owner antes (llamada al teléfono registrado en el alta; ver `docs/reset-totp-owner.md`).

Además de borrar los factores, cierra todas las sesiones del owner (las de Supabase Auth, con sus refresh tokens): el
autenticador perdido puede estar en manos de otra persona, y una sesión abierta no necesita el segundo factor para
seguir. Solo se cierran las del usuario afectado, nunca las de otros usuarios del mismo negocio ni de otros negocios.
El access token ya emitido vale hasta su vencimiento propio (minutos), pero ya no se puede refrescar.

El factor y las sesiones son de la CUENTA: si la cuenta está en varios negocios, el reset vale en todos. Cada uno de
los demás (pertenencias aceptadas de negocios no purgados,
también desactivadas) recibe su propia fila `account_totp_reset`, sin motivo, sin el rol ni nada que
nombre a otro negocio; el resultado dice solo cuántos son (`otros_negocios`), para que el panel lo advierta.

Garantías:
  - Exige un motivo de texto (1 a 500 caracteres) y deja `audit_log` con el actor (el del JWT), el negocio, el
    usuario, el motivo y la cantidad de factores borrados. Nunca ids de factor, claves ni códigos.
  - Audita ANTES de borrar (`owner_totp_reset_requested`, en su propia transacción) y después deja el resultado
    (`owner_totp_reset` o `owner_totp_reset_failed`): un borrado a medias no queda sin rastro.
  - Orden: cierra las sesiones, borra los factores y vuelve a cerrar las sesiones. El primer cierre deja al atacante
    sin sesión mientras se borra; el segundo cierra la ventana en la que una sesión abierta con el factor viejo (un
    login completado entre el primer cierre y el borrado) habría sobrevivido. Si el primer cierre falla, el factor
    sigue ahí (no queda un owner sin segundo factor y con sesiones vivas); si falla el borrado, las sesiones ya están
    cerradas y el reintento completa el resto; si falla el segundo cierre, el reintento lo repite. Todos los pasos
    son idempotentes.
  - Cualquier excepción de la Auth Admin API (red, timeout, respuesta inesperada) es `FactoresNoDisponibles`: nunca
    llega como 500.
  - Idempotente: repetirlo (reintento tras un corte, o dos admins a la vez) borra lo que quede y responde 0 si no
    había nada. Un 404 de la Auth Admin API al borrar un factor cuenta como ya borrado.
  - Solo el owner del negocio indicado: un usuario de otro negocio o que no es owner es `UsuarioNoEsOwner`.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from platform_audit import registrar
from platform_tenancy import admin_tx

from platform_admin.errores import (
    ErrorDominioAdmin,
    FactoresNoDisponibles,
    MotivoInvalido,
    OwnerSinCuenta,
    SesionesNoCerradas,
    SesionesNoCerradasTrasBorrar,
    TenantNoEncontrado,
    UsuarioNoEsOwner,
)

_log = logging.getLogger("platform_admin.reset_totp")

MOTIVO_MAXIMO = 500

ACCION_SOLICITADO = "owner_totp_reset_requested"
ACCION_HECHO = "owner_totp_reset"
ACCION_FALLIDO = "owner_totp_reset_failed"
# La fila de los demás negocios de la cuenta. Sin "owner": ahí la persona puede no serlo.
ACCION_CUENTA = "account_totp_reset"


class ClienteFactoresAuth(Protocol):
    """Lo mínimo que el reset necesita de la Auth Admin API."""

    async def listar_factores_totp(self, auth_user_id: uuid.UUID) -> list[str]: ...

    async def eliminar_factor(self, auth_user_id: uuid.UUID, factor_id: str) -> bool: ...


@dataclass(frozen=True)
class ResultadoResetTotp:
    tenant_id: uuid.UUID
    usuario_id: uuid.UUID
    factores_eliminados: int
    sesiones_cerradas: int = 0
    auth_user_id: uuid.UUID | None = None  # la cuenta de Auth del owner: para avisarle por email
    otros_negocios: int = 0  # cuántos negocios más tiene la cuenta (solo la cantidad)


def _validar_motivo(motivo: Any) -> str:
    if not isinstance(motivo, str) or not motivo.strip():
        raise MotivoInvalido("motivo: es obligatorio y no puede estar vacío")
    limpio = motivo.strip()
    if len(limpio) > MOTIVO_MAXIMO:
        raise MotivoInvalido(f"motivo: máximo {MOTIVO_MAXIMO} caracteres")
    return limpio


async def _buscar_owner(conn: Any, tenant_id: Any, usuario_id: Any) -> Any:
    if await conn.fetchval("select 1 from public.tenants where id = $1", tenant_id) is None:
        raise TenantNoEncontrado("El tenant no existe")
    if usuario_id is None:
        fila = await conn.fetchrow(
            "select id, auth_user_id from public.tenant_users where tenant_id = $1 and is_owner "
            "order by created_at, id limit 1",
            tenant_id,
        )
    else:
        fila = await conn.fetchrow(
            "select id, auth_user_id from public.tenant_users where tenant_id = $1 and id = $2 and is_owner",
            tenant_id,
            usuario_id,
        )
    if fila is None:
        raise UsuarioNoEsOwner("El usuario no es el owner de este negocio")
    if fila["auth_user_id"] is None:
        raise OwnerSinCuenta("El owner no tiene cuenta vinculada: no hay factor que borrar")
    return fila


async def _otras_pertenencias(conn: Any, auth_user_id: Any, tenant_id: Any) -> list[Any]:
    """Las filas de la cuenta en los demás negocios, en orden de negocio (el `audit_log` toma un lock por negocio).

    Una invitación sin aceptar no cuenta: ese negocio todavía no tiene que saber que la cuenta existe.
    """
    return await conn.fetch(
        "select tu.id, tu.tenant_id from public.tenant_users tu join public.tenants t on t.id = tu.tenant_id "
        "where tu.auth_user_id = $1 and tu.tenant_id <> $2 and tu.aceptada_at is not null and t.status <> 'purged' "
        "order by tu.tenant_id",
        auth_user_id,
        tenant_id,
    )


async def _borrar_factores(cliente: ClienteFactoresAuth, auth_user_id: uuid.UUID) -> int:
    """Borra los factores TOTP. Cualquier fallo de la Auth Admin API es `FactoresNoDisponibles` (sin detalle ni PII)."""
    borrados = 0
    try:
        for factor_id in await cliente.listar_factores_totp(auth_user_id):
            if await cliente.eliminar_factor(auth_user_id, factor_id):
                borrados += 1
    except ErrorDominioAdmin:
        raise
    except Exception as exc:
        _log.warning("borrado_factores_fallido: %s", type(exc).__name__)
        falla = FactoresNoDisponibles("No se pudo borrar el factor: reintentá en unos segundos")
        falla.auth_user_id, falla.factores_borrados = auth_user_id, borrados
        raise falla from None
    return borrados


async def _cerrar_sesiones(pool: Any, actor_id: Any, auth_user_id: Any) -> int:
    """Cierra las sesiones del usuario (función de base que borra `auth.sessions` y, en cascada, sus refresh tokens).

    Devuelve cuántas cerró; 0 si no tenía (repetirlo es inocuo). Una respuesta inesperada es `SesionesNoCerradas`.
    """
    async with admin_tx(pool, actor_id) as conn:
        cerradas = await conn.fetchval("select public.revoke_user_sessions($1)", auth_user_id)
    if isinstance(cerradas, bool) or not isinstance(cerradas, int) or cerradas < 0:
        raise SesionesNoCerradas("No se pudieron cerrar las sesiones del owner")
    return cerradas


async def resetear_totp_owner(
    pool: Any,
    cliente_auth: ClienteFactoresAuth,
    tenant_id: Any,
    motivo: Any,
    *,
    usuario_id: Any = None,
    actor_id: Any,
) -> ResultadoResetTotp:
    """Borra los factores TOTP del owner del negocio. Sin `usuario_id`, el del owner del negocio.

    Errores de dominio: `MotivoInvalido` (422), `TenantNoEncontrado` (404), `UsuarioNoEsOwner` y `OwnerSinCuenta`
    (409), `FactoresNoDisponibles` (la Auth Admin API falló; puede haber borrado solo una parte), `SesionesNoCerradas`
    (falló el primer cierre: no se tocó ningún factor) y `SesionesNoCerradasTrasBorrar` (falló el cierre final: el
    factor ya se borró). Los tres son reintentables.
    """
    texto = _validar_motivo(motivo)
    async with admin_tx(pool, actor_id) as conn:
        owner = await _buscar_owner(conn, tenant_id, usuario_id)
        otras = await _otras_pertenencias(conn, owner["auth_user_id"], tenant_id)
        base = {"usuario_id": str(owner["id"]), "motivo": texto}
        await registrar(conn, ACCION_SOLICITADO, "tenant_users", owner["id"], base, tenant_id=tenant_id)
    try:
        cerradas = await _cerrar_sesiones(pool, actor_id, owner["auth_user_id"])
    except ErrorDominioAdmin:
        await _auditar_aparte(pool, actor_id, tenant_id, owner["id"], ACCION_FALLIDO, {**base, "paso": "sesiones"})
        raise
    except Exception as exc:
        _log.warning("cierre_sesiones_owner_fallido: %s", type(exc).__name__)
        await _auditar_aparte(pool, actor_id, tenant_id, owner["id"], ACCION_FALLIDO, {**base, "paso": "sesiones"})
        raise SesionesNoCerradas("No se pudieron cerrar las sesiones del owner: reintentá en unos segundos") from None
    try:
        borrados = await _borrar_factores(cliente_auth, owner["auth_user_id"])
    except FactoresNoDisponibles as falla:
        if cerradas or falla.factores_borrados:
            await _auditar_otros_aparte(pool, actor_id, otras, falla.factores_borrados)
        await _auditar_aparte(
            pool,
            actor_id,
            tenant_id,
            owner["id"],
            ACCION_FALLIDO,
            {**base, "paso": "factores", "sesiones_cerradas": cerradas},
        )
        raise
    # Segundo cierre: una sesión abierta con el factor viejo mientras se borraba no puede sobrevivir al reset.
    try:
        cerradas += await _cerrar_sesiones(pool, actor_id, owner["auth_user_id"])
    except Exception as exc:
        if not isinstance(exc, ErrorDominioAdmin):
            _log.warning("recierre_sesiones_owner_fallido: %s", type(exc).__name__)
        if cerradas or borrados:
            await _auditar_otros_aparte(pool, actor_id, otras, borrados)
        await _auditar_aparte(
            pool,
            actor_id,
            tenant_id,
            owner["id"],
            ACCION_FALLIDO,
            {**base, "paso": "sesiones_final", "factores_eliminados": borrados},
        )
        falla_final = SesionesNoCerradasTrasBorrar(
            "No se pudieron cerrar las sesiones del owner: reintentá en unos segundos"
        )
        falla_final.auth_user_id, falla_final.factores_borrados = owner["auth_user_id"], borrados
        raise falla_final from None
    try:
        async with admin_tx(pool, actor_id) as conn:
            await registrar(
                conn,
                ACCION_HECHO,
                "tenant_users",
                owner["id"],
                {**base, "factores_eliminados": borrados, "sesiones_cerradas": cerradas},
                tenant_id=tenant_id,
            )
            for fila in otras:
                await _registrar_en_otro(conn, fila, borrados)
    except Exception as exc:
        # Los factores ya se borraron: quien atiende el error tiene que poder avisarle al owner igual.
        if borrados > 0:
            exc.auth_user_id = owner["auth_user_id"]  # type: ignore[attr-defined]
            exc.factores_borrados = borrados  # type: ignore[attr-defined]
        raise
    return ResultadoResetTotp(
        tenant_id=tenant_id,
        usuario_id=owner["id"],
        factores_eliminados=borrados,
        sesiones_cerradas=cerradas,
        auth_user_id=owner["auth_user_id"],
        otros_negocios=len(otras),
    )


async def _registrar_en_otro(conn: Any, fila: Any, borrados: int) -> None:
    # Sin motivo (es texto libre y puede nombrar al negocio desde el que se pidió) ni sesiones (son de toda la cuenta).
    meta = {"usuario_id": str(fila["id"]), "factores_eliminados": borrados}
    await registrar(conn, ACCION_CUENTA, "tenant_users", fila["id"], meta, tenant_id=fila["tenant_id"])


async def _auditar_otros_aparte(pool: Any, actor_id: Any, otras: list[Any], borrados: int) -> None:
    """Mejor esfuerzo, como `_auditar_aparte`: un reset a medias también queda en los demás negocios."""
    if not otras:
        return
    try:
        async with admin_tx(pool, actor_id) as conn:
            for fila in otras:
                await _registrar_en_otro(conn, fila, borrados)
    except Exception as exc:
        _log.warning("auditoria_reset_totp_fallida: %s", type(exc).__name__)


async def _auditar_aparte(pool: Any, actor_id: Any, tenant_id: Any, usuario_id: Any, accion: str, meta: dict) -> None:
    """Mejor esfuerzo: el error original ya es lo que se le responde al admin."""
    try:
        async with admin_tx(pool, actor_id) as conn:
            await registrar(conn, accion, "tenant_users", usuario_id, meta, tenant_id=tenant_id)
    except Exception as exc:
        _log.warning("auditoria_reset_totp_fallida: %s", type(exc).__name__)
