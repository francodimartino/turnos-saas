# Job de purga

Render Cron Job que corre `python -m jobs_purga` **una vez por día**, con el rol `purge_job` (sin grants sobre tablas).
Purga los negocios inactivos cuyo período de gracia venció, poda los mensajes entrantes viejos, reintenta las limpiezas pendientes de Google Calendar y ancla
las cabezas de la cadena de auditoría. Las variables de entorno están en el docstring de `__main__.py`.

## Una sola instancia a la vez

Al empezar, el job toma un candado de Postgres (`pg_try_advisory_xact_lock`, clave `job:purga`, función de `pg_catalog`
que `purge_job` ya puede ejecutar). Si otra corrida lo tiene, esta no espera: loguea `job_omitido` (`job` y
`motivo: otra_instancia_en_curso`) y sale con código 0 sin tocar nada. El candado es de transacción y no de sesión
porque la conexión pasa por el pooler de Supabase en modo transacción; vive en una transacción abierta durante toda la
corrida (una conexión del pool, que por eso necesita al menos dos) y la base lo libera sola si el proceso muere.

## Poda de los mensajes entrantes

Después de la purga, haya o no negocios para purgar, llama a `prune_inbound_messages()`: borra de todos los negocios las
filas de `inbound_messages` (la marca contra mensajes repetidos, sin texto) de más de 7 días. Telegram no guarda un
update sin entregar más de 24 horas. La falla de la purga de un negocio no impide la poda; si falla la poda se reporta,
el resto de la corrida sigue y el job sale con código 1. El log `purga_terminada` lleva `mensajes_podados` (cuántas
filas borró; `null` si la poda falló o la corrida se omitió).

## Eventos de seguridad

Cada corrida deja un `ejecucion_job` (recurso `purga`: `ok`, o `fallido` con motivo `con_fallos` o `caido`, u `ok` con
`otra_instancia_en_curso`). Cada negocio vencido deja un `borrado_datos` (recurso `negocio:<id>`; `ok`, o `fallido` con
el paso que cortó la cascada como motivo) y, si falló un paso que habla con un servicio externo (calendario, cuentas de
Auth, logo), un `fallo_integracion`. Solo ids de negocio, sin actor ni IP.

## Reanudar una corrida cortada

Un negocio se purga paso a paso y cada paso es idempotente: si la corrida se corta, el negocio queda `purging` y la
corrida siguiente lo retoma desde el principio sin repetir lo ya hecho (no vuelve a borrar cuentas ya borradas).
Un negocio que falla no frena a los demás, y el job sale con código 1 para que Render avise por email.

## Cliente HTTP

El job arma un único cliente HTTP (`crear_cliente_http`) para la Auth Admin de Supabase y para Google Calendar, y sale por `TransporteSeguro`: solo habla con el host de `SUPABASE_URL` y con los de Google. Un destino privado (también si el DNS de un host permitido resuelve a una IP privada) o fuera de la lista falla sin enviar el pedido: al eliminar una cuenta el tenant queda como fallido en el paso `delete_auth_accounts` (el job sale con código 1 y la corrida siguiente lo reintenta) y la limpieza de Calendar queda pendiente con su motivo de red. Nada de eso llega como una excepción sin tratar. Los destinos de Google son fijos, así que "fuera de la lista" solo aplica a la Auth Admin. Una `SUPABASE_URL` `http` de loopback solo se admite fuera de producción; en producción el job no arranca (`ConfigInvalida`).
