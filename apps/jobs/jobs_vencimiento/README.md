# Job de vencimiento

Render Cron Job que corre `python -m jobs_vencimiento` **cada 15 minutos** (`*/15 * * * *`), con el rol `scheduler_job`,
que no tiene grants sobre tablas: solo ejecuta funciones `SECURITY DEFINER`.

## Qué hace en cada corrida

1. Lista los negocios con algo para vencer (`tenants_con_vencimientos`) y, por cada uno y en su propia transacción,
   vence sus turnos `pending` (`expire_pending_bookings`) y revierte sus cambios de horario pendientes vencidos
   (`revert_expired_booking_changes`): el turno vuelve a su horario original o, si ese horario ya pasó, se cancela y se
   avisa a la persona y al negocio. Los avisos quedan encolados en el outbox; el job no envía nada.
2. Poda, para toda la base y cada una en su propia transacción:
   - las sesiones del bot sin actividad (`prune_bot_sessions`);
   - las filas ya cerradas del outbox (`prune_notification_outbox`, `OUTBOX_RETENCION_DIAS`, 30 por defecto);
   - los datos efímeros de la web (`podar_datos_web_vencidos`);
   - la lista de espera y los avisos de hueco, 30 días después de la fecha pedida u ofrecida
     (`podar_lista_espera_vencida`);
   - los enlaces de turno y las confirmaciones de asistencia, 30 días después de la fecha del turno
     (`podar_enlaces_turno_vencidos`);
   - el registro de envíos manuales, 12 meses después de confirmado el envío (`podar_envios_manuales_vencidos`);
   - las filas del tope general de pedidos de código, una hora después (`podar_pedidos_codigo_web_global`).

## Retención de los datos efímeros de la web

| Tabla | Se conserva |
|---|---|
| `codigos_web` | 1 hora desde su creación |
| `reservas_web_ip` | 1 hora desde su creación |
| `fallos_codigo_web` | 1 hora desde su creación |
| `pedidos_codigo_web_global` (`web_pedidos_globales_borrados`) | 1 hora desde su creación; con el job cada 15 minutos, hasta 75 |
| `claves_reserva_web` y `claves_idempotencia_panel` (se cuentan juntas en `claves`) | 24 horas desde su creación |
| `sesiones_web` (no se informan en el resultado) | 24 horas desde que la sesión deja de valer: cerrada, vencida, 14 días sin uso o 30 desde su creación |

Un registro de exactamente 1 hora (o 24 horas) todavía se conserva; se borra en la primera corrida posterior a
superarlo. Como el job corre cada 15 minutos, **un registro vencido se borra, como máximo, 15 minutos después de
cumplir su retención**, aunque su negocio no tenga tráfico. Si una corrida falla, la siguiente (15 minutos después)
lo recupera.

La poda toma las filas con `FOR UPDATE SKIP LOCKED`, de a lotes de 1000 y con un máximo de 100 lotes por tabla y por
corrida (100 mil filas): una fila que otra transacción tiene tomada se salta y queda para la corrida siguiente, y un
atraso grande se absorbe en varias corridas.

## Una sola instancia a la vez

Al empezar, el job toma un candado de Postgres (`pg_try_advisory_xact_lock`, clave `job:vencimiento`, función de
`pg_catalog` que `scheduler_job` ya puede ejecutar). Si otra corrida lo tiene, esta no espera: loguea `job_omitido`
(`job` y `motivo: otra_instancia_en_curso`) y sale con código 0 sin tocar nada. El candado es de transacción y no de
sesión porque la conexión pasa por el pooler de Supabase en modo transacción; vive en una transacción abierta durante
toda la corrida (una conexión del pool, que por eso necesita al menos dos) y la base lo libera sola si el proceso muere.
Si no se puede consultar la base, el job falla con código 1.

Una corrida cortada a la mitad no deja negocios a medio vencer: cada negocio y cada paso son su propia transacción, y
volver a correrla termina lo que faltó sin duplicar avisos (el vencimiento es idempotente).

## Fallos y monitoreo

- Cada paso (cada negocio, cada poda) se aísla: si uno falla se reporta a Sentry y se loguea solo con el tipo del error
  y, si corresponde, el `tenant_id`; los demás siguen, y el job sale con código 1 para que Render avise por email.
- La poda de la web falla por separado: si no se puede, el resto de la corrida queda hecho y el fallo se registra.
- El monitor de cron de Sentry es `vencimiento-turnos` (`VENCIMIENTO_CRON`, igual al horario del Cron Job). Sin
  `SENTRY_DSN` no hay monitor.
- El log `vencimiento_terminado` trae solo contadores, entre ellos `web_codigos_borrados`, `web_reservas_ip_borradas`,
  `web_fallos_borrados`, `web_claves_borradas` y `web_cambios_email_borrados`. Nunca datos personales.

## Eventos de seguridad

Cada corrida deja un `ejecucion_job` (recurso `vencimiento`): `ok` si fue limpia, `fallido` con motivo `con_fallos` o
`caido`, y `ok` con motivo `otra_instancia_en_curso` si otra corría. No lleva actor, IP ni datos de los negocios.

## Variables de entorno

`SCHEDULER_DATABASE_URL` (obligatoria), `SENTRY_DSN`, `VENCIMIENTO_CRON` y `OUTBOX_RETENCION_DIAS` (opcionales).
