"""Denuncia de un negocio desde la web pública (ARCHITECTURE.md §2.12).

  POST /negocios/{slug}/reportes   envía a la casilla de contacto de la plataforma una denuncia con un motivo (lista
                                   cerrada) y un texto corto

Sin sesión ni cuenta, y sin guardar nada de quien denuncia: la denuncia viaja por email y en la base solo queda el
conteo de los topes (por IP y por IP y negocio), como HMAC. Pasa por Turnstile: un captcha inválido es 400
`turnstile_invalido` y, si Turnstile no responde, 503 `turnstile_no_disponible`. Los topes pasados son 429
`demasiados_pedidos` con `Retry-After`. Si el proveedor de email falla, 503 `envio_no_disponible`.

Un negocio inexistente (o con una forma de slug que ninguno puede tener) responde exactamente igual que uno existente
(202 `recibida`): el tope se cuenta antes de buscar el negocio y no se envía nada. El aviso solo lleva el negocio
denunciado. Un slug más largo que el tope es 422 como en toda ruta, sin mirar si existe.
`POST` exige `Origin` propio (`MiddlewareOrigen`, en `app.py`). Este módulo solo traduce HTTP: las reglas están en
`reportes`, las llamadas externas en `externos`.
"""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from turnos_http import error_http
from turnos_observabilidad import reportar_a_sentry
from turnos_proteccion_login import ip_real, ip_visitante

from web_backend import acceso, eventos, externos, negocio, reportes
from web_backend.dependencias import (
    abrir_sin_contexto,
    config_actual,
    correo_actual,
    fijar_tenant_para_logs,
    pool_actual,
    turnstile_actual,
)
from web_backend.esquemas_reportes import DenunciaIn
from web_backend.respuestas_error import errores
from web_backend.respuestas_reportes import DenunciaOut
from web_backend.rutas_negocio import Slug

_log = logging.getLogger(__name__)

router = APIRouter(tags=["denuncias"])

Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Turnstile = Annotated[Any, Depends(turnstile_actual)]
Correo = Annotated[Any, Depends(correo_actual)]

ESPERA_SERVICIO_EXTERNO_SEG = 5


def _con_espera(error: HTTPException, segundos: int) -> HTTPException:
    error.headers = {"Retry-After": str(segundos)}
    return error


@router.post(
    "/negocios/{slug}/reportes",
    status_code=202,
    response_model=DenunciaOut,
    responses=errores(400, 429, escribe=True, sin_404=True),
)
async def denunciar_negocio(
    slug: Slug,
    datos: DenunciaIn,
    request: Request,
    pool: Pool,
    config: Configuracion,
    turnstile: Turnstile,
    correo: Correo,
):
    ip = ip_real(request, config.ip)
    ip_captcha = ip_visitante(request, config.ip)  # a Turnstile va la IP real, no la clave agrupada del tope
    try:
        await externos.verificar_captcha(turnstile, datos.turnstile_token, ip_captcha, "denunciar")
    except externos.CaptchaInvalido:
        raise error_http(400, "turnstile_invalido", "No pudimos verificar que sos una persona.") from None
    except externos.CaptchaNoDisponible:
        eventos.fallo_integracion(None, "turnstile", "no_disponible")
        raise _con_espera(
            error_http(
                503,
                "turnstile_no_disponible",
                "No pudimos verificar que sos una persona. Probá de nuevo en unos minutos.",
            ),
            ESPERA_SERVICIO_EXTERNO_SEG,
        ) from None
    limites = reportes.LimitesDeDenuncias(por_ip=config.limite_reportes_por_ip)
    try:
        async with abrir_sin_contexto(pool) as conn, conn.transaction():
            await reportes.registrar_intento(conn, clave=config.clave_hmac, ip=ip, slug=slug, limites=limites)
    except acceso.TopeExcedido as tope:
        raise _con_espera(
            error_http(429, "demasiados_pedidos", "Enviaste demasiadas denuncias. Probá de nuevo más tarde."),
            tope.espera_seg,
        ) from None
    async with abrir_sin_contexto(pool) as conn:
        resuelto = await negocio.resolver_slug(conn, slug)
    if resuelto is None:
        return DenunciaOut(estado="recibida")
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        asunto, texto = reportes.armar_email(
            nombre=resuelto.nombre, slug=resuelto.slug_vigente, motivo=datos.motivo, texto=datos.texto
        )
        try:
            await externos.enviar_denuncia(correo, config.reportes_destino, asunto, texto)
        except Exception as error:
            if not isinstance(error, externos.EnvioNoDisponible):
                _log.warning("envio_denuncia_inesperado")
                # Solo el tipo: el mensaje de la excepción puede traer el texto de la denuncia.
                reportar_a_sentry("envio_denuncia_inesperado", motivo=type(error).__name__)
            eventos.fallo_integracion(resuelto.tenant_id, "email", "envio_fallido")
            raise _con_espera(
                error_http(
                    503, "envio_no_disponible", "No pudimos enviar la denuncia. Probá de nuevo en unos minutos."
                ),
                ESPERA_SERVICIO_EXTERNO_SEG,
            ) from None
        _log.info("denuncia_enviada", extra={"motivo": datos.motivo})
    return DenunciaOut(estado="recibida")
