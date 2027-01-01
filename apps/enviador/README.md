# Enviador

Servicio siempre activo que procesa el outbox de avisos (`notification_outbox`): envía por Telegram y por email, y sincroniza Google Calendar de los turnos que cambia la web y de los que pasan a otra cuenta de Google al cambiarla. Corre con el rol de base `enviador`, que solo ejecuta funciones. El diseño está en `ARCHITECTURE.md` (§5.4.1 y §6.4); las variables de entorno, en `.env.example` y `docs/deploy.md`.

## Retiro de Google Calendar

Además del outbox, cada 30 segundos atiende los retiros pendientes (`retiro_calendario.py`, `ARCHITECTURE.md` §7.1): borra los eventos futuros, revoca el permiso y borra la conexión. Desconectar a mano el calendario o borrar a un profesional deja en la misma cola un retiro sin eventos: solo se revoca el permiso, los eventos quedan en el calendario. Si no puede revocarlo, el retiro queda `sin_revocar`, auditado y reportado. Usa las mismas variables de Google que la sincronización; sin ellas espera y, al vencer el plazo, borra la conexión y registra cuántos eventos pudieron quedar.

## Emails de aviso

- **Motivo del rechazo**: el aviso `turno_rechazado` agrega el motivo que escribió el negocio, si lo hay. No viaja en el outbox: el enviador lo pide al enviar con `motivo_rechazo_outbox`.
- **Cambio de persona** (`turno_reasignado`): se arma al enviar con `reasignacion_de_outbox` (lo vigente; si no hay nada que avisar, la fila se descarta), con asunto y cuerpo propios para el email y otro texto para Telegram, y crea el enlace privado del turno. La dirección de la web sale de `WEB_ORIGIN` (vacía: `https://agendemos.ar`).
- **Asunto**: lleva el nombre del negocio de la fila, después del asunto de la plantilla: `Tu turno fue confirmado · Peluquería Sol`. El nombre sale de `resolve_outbox_delivery` (`negocio_nombre`), que siempre devuelve el del negocio de la fila, así que nunca aparece el de otro negocio.
- **Saneado** (`turnos_negocio.asunto_con_negocio`): los saltos de línea y demás caracteres de control pasan a espacio (un salto permitiría inyectar encabezados, como un `Bcc`), los caracteres de formato invisibles se quitan, los espacios repetidos se unen y el nombre se corta en 60 caracteres con `…`. Un nombre vacío o sin nada visible deja el asunto como estaba. Los emails son de texto plano, sin HTML: `<`, `&` y las comillas se envían tal cual y no se interpretan.
- **Sin nombre del negocio**: si el nombre falta, viene nulo o queda vacío tras quitar los espacios, el aviso sale igual (no se descarta ni se reintenta). El asunto queda sin el sufijo (`Tu turno fue confirmado`) y el cuerpo que nombra al negocio dice "el negocio" (por ejemplo, el aviso de un cambio de horario que venció con el turno cancelado). Cada vez deja un `warning` `negocio_sin_nombre` con el `tenant_id` y el `outbox_id`, sin datos personales.
- **Reply-To**: no se envía. El negocio no tiene un email de contacto modelado: `tenants` no tiene esa columna y `tenants.settings` solo admite las claves de reserva, cancelación y marca (`logo_ruta` y colores). Agregarlo (columna o clave de `settings`, validación, pantalla del dashboard y que `resolve_outbox_delivery` lo devuelva) es un cambio aparte; mientras tanto, responder a un aviso va al remitente `@agendemos.ar`.

## Cliente HTTP

El cliente HTTP de Telegram y de Google Calendar se arma al arrancar (`crear_cliente_http`) y sale por `TransporteSeguro`: solo habla con los hosts de Telegram y de Google. Un destino privado o uno fuera de la lista fallan sin enviar el pedido y el envío se trata como una falla de red: la fila queda `pending` y se reintenta, no se pierde. Una redirección nunca se sigue: el 3xx llega como una respuesta más. Una `TELEGRAM_API_BASE_URL` de loopback (simulador local) solo se admite fuera de producción; en producción el servicio no arranca (`ConfigInvalida`).
