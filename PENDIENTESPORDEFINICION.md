# Pendientes por definición

> Registro vivo de decisiones de arquitectura todavía abiertas o diferidas a propósito. Revisar periódicamente — cuando una se cierre, se mueve a `ARCHITECTURE.md` con su decisión final y se borra de acá.

## Decisiones diferidas a propósito (no bloquean el trabajo actual)

- **Triple fila si el tenant recarga manualmente a alguien ya anonimizado antes de que esa persona le responda al bot** — si una persona pide borrar sus datos, el tenant la vuelve a cargar manualmente sin saber que ya existía (el teléfono de la fila vieja quedó en `null` y su `channel_user_id` reemplazado por un hash tras anonimizar, `ARCHITECTURE.md` §2.3), y esa persona después le escribe al bot y elige "empezar de cero" (§2.3), se crea una tercera fila en vez de fusionarse con la que el tenant ya cargó. Edge case raro, aceptado sin resolver por ahora — si se vuelve un problema real, se define un mecanismo de fusión/alerta en ese momento.

- **Impersonación con escritura en el panel admin** — el MVP del panel admin (`ARCHITECTURE.md` §2.11) solo permite impersonar en modo lectura; si en algún momento hace falta poder operar el dashboard de un tenant como soporte activo (no solo diagnosticar), se define ahí el mecanismo y el audit trail reforzado que necesitaría.

- **Panel admin unificado cross-producto** — se eligió un panel admin por producto (§2.11) en vez de uno solo que muestre los productos juntos. Si en algún momento la fricción de tener 3 logins separados pesa más que el aislamiento, se reconsidera.

- **Revocar a mano un enlace reenviado** — ninguna ruta revoca un enlace de turno ni un aviso de hueco, y cada mensaje preparado emite uno nuevo sin revocar los anteriores. Hoy un enlace de turno se corta cancelando el turno. La base y el rol del panel ya lo permiten: falta la ruta y la pantalla. Contexto: `ARCHITECTURE.md` §2.12 y §7.1, `docs/seguridad/modelo-amenazas.md`.

- **Recordatorio de un turno que se movió** — el registro de envíos no guarda para qué horario fue, así que sigue figurando "recordatorio enviado" después de mover el turno (la confirmación del cliente sí se borra). Cambiarlo pide una migración. Contexto: `ARCHITECTURE.md` §7.1.

- **"Sin confirmar" en Hoy incluye turnos que ya pasaron** — cuenta todos los de hoy con recordatorio y sin confirmación. Falta decidir si se limita a los que no empezaron. Contexto: `ARCHITECTURE.md` §7.1.

- **Pedido de acceso sin exportación** — las notas internas las entrega el negocio a mano, y los pedidos de lista de espera cerrados, los avisos de hueco y los envíos manuales no tienen pantalla: se consultan en la base. Contexto: `docs/seguridad/derechos-titulares.md`.

- **Política de privacidad y datos nuevos** — el texto público de la web no menciona la lista de espera, los enlaces privados, las confirmaciones, las notas internas ni los mensajes por WhatsApp. Para la revisión legal. Contexto: `docs/seguridad/mapa-datos.md`.

- **Plazo del tope entre negocios** — `pedidos_codigo_web_global` (HMAC de email o de IP) solo se poda cuando entra un pedido nuevo, así que sin tráfico las filas quedan sin plazo, aunque la política de privacidad dice que los registros anti-abuso duran hasta 60 minutos. Contexto: `docs/seguridad/mapa-datos.md`.

- **Soporte a sucursales (multi-location por tenant)** — por ahora un tenant = un local físico. Si un cliente tuyo aparece con varias sucursales, se define en ese momento si conviene modelar una entidad `locations` bajo el tenant (con su propio alcance de RLS) o si sigue siendo un tenant por sucursal. Contexto: `ARCHITECTURE.md` §2.5.

- **Proveedor de WhatsApp Business API (BSP)** — el piloto sale con Telegram y la web de reservas, y WhatsApp llega después del piloto, para validar el producto antes de pagarlo (`ARCHITECTURE.md` §2.6, §2.12). Cada tenant tiene su propio número verificado (mismo patrón que Telegram, `ARCHITECTURE.md` §2.6). Falta decidir el proveedor concreto: Meta Cloud API directo, o un BSP como Twilio/360dialog. También sigue sin decidir si la lógica del bot en WhatsApp es determinística (igual que Telegram) o un bot agéntico con Claude vía MCP (Model Context Protocol). La verificación de firma del webhook de WhatsApp quedó marcada provisoria hasta esta decisión (el patrón "verificar firma → resolver tenant por `phone_number_id`" ya está fijo). Contexto: `ARCHITECTURE.md` §2.6, §4 (`platform_notifications`).

- **Modelo de monetización de Franco hacia sus tenants** — no decidido si el cobro de la suscripción del SaaS es gestionado por el sistema (integración de pagos, `platform_billing` "hacia arriba") o manual/fuera del sistema (factura o transferencia aparte), y puede variar por producto. El esquema (`tenants.plan`/`tenants.status`) ya quedó diseñado para soportar cualquiera de las dos sin romperse. Contexto: `ARCHITECTURE.md` §1.3.

- **Recordatorios automáticos antes del turno** (ej. 24 h antes) — diferidos a propósito: en WhatsApp, un mensaje iniciado por el negocio requiere plantillas aprobadas por Meta y depende del BSP (arriba). El sistema manda solo la confirmación al reservar y los avisos de aprobación/vencimiento; el recordatorio lo manda el negocio a mano desde su WhatsApp, con el texto y el enlace que prepara el panel (`ARCHITECTURE.md` §7.1). Contexto: `ARCHITECTURE.md` §2.6.

- **Modo de confirmación 'deposit' (con seña)** — existe en el modelo (`professional_services.confirmation_mode`) pero no se puede elegir hasta integrar el cobro con `platform_payments`. Contexto: `ARCHITECTURE.md` §7.1.

- **Webhook de Mercado Pago: resolución de tenant y verificación de firma** — mismo problema que el webhook del bot (previo al contexto de tenant, credencial por tenant), sin resolver porque el cobro no entra en el piloto. Cuando se integre `platform_payments`, se define con el mismo patrón de `ARCHITECTURE.md` §2.6 (identificador no secreto por tenant → función `SECURITY DEFINER` → verificación con la credencial del tenant). Contexto: §3.2, §3.7, §4.3.

- **Point-in-time recovery de Supabase** — diferido por costo (~USD 100/mes sobre el plan Pro). Producción arranca en Free y pasa a Pro con backups diarios antes del primer tenant piloto; PITR se reevalúa cuando haya tenants que paguen. El checklist de restauración (§6.5) aplica igual a un backup diario. Contexto: `ARCHITECTURE.md` §3.7.

- **Subdominio por negocio para la web de reservas** (`<slug>.agendemos.ar`) — se eligió la ruta (`agendemos.ar/<slug>`) porque entra en el hosting planeado y deja un solo origen para la API pública. Si un negocio lo pide como diferencial, se suma después sin romper los links existentes (exige hostear esa web donde se acepten subdominios comodín con Cloudflare delante, lista de slugs reservados y control de origen por patrón). Contexto: `ARCHITECTURE.md` §2.12.

- **WhatsApp para identificar al cliente de la web de reservas** — en el piloto el cliente se identifica con un código por email y se vincula por email verificado. El objetivo final es un código por WhatsApp (verifica el teléfono) y vincular por teléfono verificado, como el bot (§2.8). Atado a la integración de WhatsApp (proveedor pendiente, arriba). Contexto: `ARCHITECTURE.md` §2.12.

- **Mini sitio pago del negocio** — la página pública muestra reserva, datos del local, logo y colores del negocio. Un mini sitio (redes, fotos de trabajos, descripción) se ofrecería como opción paga aparte; queda para después, atado a definir planes y cobro (monetización, arriba). Contexto: `ARCHITECTURE.md` §2.12, §1.3.

- **Revisión legal de la política de privacidad** — `agendemos.ar/privacidad` muestra una política redactada desde lo que el sistema hace (datos, finalidades, proveedores, plazos y derechos de la Ley 25.326). Es un borrador: antes de abrir la web al público, Franco la revisa (idealmente con un abogado) y, si cambia el texto, se cambia `VERSION_POLITICA` en `apps/web-frontend/src/politica.ts` y en `apps/web-backend/web_backend/politica.py` (un test las compara, y otro compara los plazos con los del servicio): quienes ya aceptaron la anterior vuelven a aceptar la nueva en su próxima reserva. Contexto: `ARCHITECTURE.md` §2.12, §1.5.

- **Dashboard de métricas de negocio** (ej. tenants activos, turnos/ventas de la semana, tasa de notificaciones fallidas) — no entró en el MVP del panel admin (§2.11) ni en observabilidad (§6). Si hace falta, se define cuando surja la necesidad concreta.

## Secciones del SDD todavía sin ronda de definición

Ninguna por ahora: la política de cancelación y reprogramación se definió en la ronda de la web de reservas (`ARCHITECTURE.md` §2.12, §7.1).
