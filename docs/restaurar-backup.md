# Restaurar un backup sin traer de vuelta lo que se borró

Un backup conserva los datos tal como estaban el día de la copia. Si después una persona pidió borrar sus datos o se
purgó un negocio, restaurar la copia los trae de vuelta. Este procedimiento los vuelve a borrar. La restauración en sí
(bajar el objeto, descifrarlo, `pg_restore`) está en [`docs/deploy.md`](deploy.md#restaurar-desde-el-backup-externo);
el criterio de fondo, en `ARCHITECTURE.md` §6.5.

## Qué hace el script

`scripts/reaplicar_borrados.py` recibe el instante de la copia, lee de `audit_log` lo registrado desde entonces y lo
reaplica con las funciones de la base que ya usa la aplicación:

- cada `anonymize_end_customer` posterior: vuelve a ejecutar `anonymize_end_customer` sobre la misma persona, con su
  negocio en contexto;
- cada purga de negocio posterior (`tenant_purge_step` con los pasos `anonymize_end_customers` o
  `mark_tenant_purged`): vuelve a ejecutar `purge_tenant_data`. Las personas de ese negocio no se listan aparte.

No escribe SQL contra las tablas. Es idempotente (correrlo otra vez deja lo mismo) y **por defecto solo simula**: lista
lo que haría y no abre conexión con la base restaurada. Con `--aplicar` ejecuta, un registro por vez y cada uno en su
transacción con un tope de espera por bloqueos (`--espera-bloqueo`, 5 s por defecto): una falla no corta a las demás
y el código de salida es 1 si alguna falló (se puede volver a correr).

Un registro cuya persona o negocio no existe en la copia (se creó después del backup) se **omite**, y también una purga
que la base rechaza porque el negocio fue reactivado. Ninguno es un error.

## Por qué hay que exportar antes de restaurar

`audit_log` vive en la misma base que se restaura y también vuelve atrás: la copia restaurada no sabe nada de lo
posterior. La lista tiene que salir de una base que todavía conserve la auditoría:

1. **Antes de restaurar**, contra la base actual, exportar la lista:

   ```bash
   REAPLICAR_AUDITORIA_URL=... python scripts/reaplicar_borrados.py \
     --fecha 2026-12-01T09:00:00-03:00 --exportar borrados.json
   ```

   La fecha es el instante de la copia que se va a restaurar. Con hora hay que indicar la zona (`Z` o `+hh:mm`); un
   día solo vale 00:00 UTC. Se incluye lo registrado desde ese instante inclusive: reaplicar de más es inocuo.
2. Restaurar la copia (ver `docs/deploy.md`) y dejar la base restaurada con las migraciones al día, la clave HMAC y los
   roles de login (`scripts/setup_proyecto.py`).
3. **Simular** contra la base restaurada y revisar el resumen:

   ```bash
   python scripts/reaplicar_borrados.py --lista borrados.json
   ```
4. **Aplicar**:

   ```bash
   REAPLICAR_ANONIMIZACION_URL=... REAPLICAR_PURGA_URL=... \
     python scripts/reaplicar_borrados.py --lista borrados.json --aplicar
   ```
5. Revisar el resumen (cantidades; por registro, estado y motivo). Si hay fallas, corregir la causa y repetir el paso 4.
6. Dejar que corra el Cron Job de purga diaria: termina los negocios que quedaron en `purging` (borra las cuentas de
   Auth que no están en otro negocio y el logo de Storage y los marca `purged`). Si se quiere antes, lanzarlo a mano desde Render.
   La misma corrida borra las marcas de mensajes entrantes (`inbound_messages`) de más de 7 días que la copia haya traído
   de vuelta (`prune_inbound_messages`).
7. Borrar `borrados.json` (tiene ids de personas y de negocios) y la copia cifrada (`.dump.age`) descargada. El volcado sin
   cifrar nunca se escribe en disco y el destino es siempre una base hosteada (`docs/deploy.md`, "Restaurar desde el
   backup externo").

Si la base anterior sigue accesible después de restaurar (por ejemplo, la restauración fue a un proyecto nuevo), se
puede saltear el archivo y usar `--fecha` directamente con `REAPLICAR_AUDITORIA_URL` apuntando a esa base. Si no hay
ninguna base con la auditoría, la lista se reconstruye a mano desde los eventos obligatorios de los logs
(`anonymize_end_customer` con su `end_customer_id` y `tenant_purge_step`), armando el archivo con el mismo formato que
genera `--exportar`.

## Con qué conexión corre

Las tres conexiones se pasan por variables de entorno, nunca por argumento, y cada una usa el rol de login de la
aplicación con el mínimo permiso. Ninguna es superusuario ni el dueño de las tablas.

| Variable | Rol | Base | Para qué |
|---|---|---|---|
| `REAPLICAR_AUDITORIA_URL` | `platform_admin` | la que conserva la auditoría | Leer `audit_log` (solo con `--fecha`) |
| `REAPLICAR_ANONIMIZACION_URL` | `dashboard_service` | la restaurada | Ejecutar `anonymize_end_customer`; el negocio en contexto hace que la base limite cada llamada a ese negocio |
| `REAPLICAR_PURGA_URL` | `purge_job` | la restaurada | Ejecutar `purge_tenant_data` y dejar la constancia `reaplicado` de cada borrado (`marcar_borrado_reaplicado`, solo este rol tiene permiso) |

Se usa el pooler en modo transacción o la conexión directa, igual que los servicios: el script no usa sentencias
preparadas ni estado de sesión. Detalle de lo que cada rol puede hacer: `supabase/inventario_privilegios.txt`.

Dos consecuencias a tener presentes:

- Las anonimizaciones reaplicadas quedan en `audit_log` con actor `staff` y sin `actor_id` (la función deriva el actor
  del rol de la conexión), no con el actor original. La constancia original está en la base anterior.
- Cada borrado reaplicado deja además una fila `reaplicado` en `audit_log` (una sola por borrado: repetir la corrida no
  agrega filas). La purga y su constancia van en la misma transacción. La anonimización usa otro rol y otra conexión:
  se anonimiza y luego se deja la constancia; si esta falla, el registro sale `fallida` con motivo `constancia_fallida`
  y alcanza con volver a correr el script.
- El script no borra cuentas de Auth ni logos: eso lo hace el Cron Job de purga, que retoma los negocios en `purging`.

## Sistemas con datos personales fuera de la base

Restaurar la base no toca estos sistemas, y borrar en la base tampoco los alcanza. Los plazos de cada proveedor no
están verificados: se completan con lo que figure en el contrato o la configuración de la cuenta.

| Sistema | Qué puede tener | Cómo se borra | Plazo de retención |
|---|---|---|---|
| Resend | Direcciones de email de destino y el contenido de los emails enviados (códigos de acceso, avisos de turnos) | Desde el panel de Resend o su API, por dirección; la aplicación no lo hace sola | a completar |
| Telegram | Mensajes del chat entre la persona y el bot; el identificador de la cuenta de Telegram | La aplicación borra el identificador de la base; los mensajes del chat los controla Telegram y la persona. No hay borrado desde el servidor | a completar |
| Sentry | Eventos de error y de monitor de cron; el filtro de datos personales (`ARCHITECTURE.md` §6.1) debería dejarlos sin datos de personas | Desde Sentry, por evento o por búsqueda, si se detecta alguno | a completar |
| Logs de Render | Eventos estructurados con `tenant_id`, `end_customer_id` y `actor_type`, sin datos personales (`ARCHITECTURE.md` §6.3). Son además el respaldo para reconstruir la lista de borrados | No se borran a pedido: caducan solos | a completar |
| Backups de Supabase | La base completa, con lo borrado después de cada copia | No se editan: caducan por retención. Por eso existe este procedimiento | 7 días (`ARCHITECTURE.md` §3.7); a confirmar con el plan contratado |
| Backup externo (R2) | El volcado cifrado de `public` y de `auth`, sin el esquema `vault` | No se puede borrar un objeto antes de que venza el bloqueo del bucket, y ese bloqueo no se quita para atender un pedido: cada copia caduca a los 30 días por la regla de ciclo de vida. Lo que se borró a pedido se vuelve a borrar al restaurar (este procedimiento) | 30 días (bloqueo y ciclo de vida del bucket, `docs/deploy.md`) |
| Logos de los negocios (Supabase Storage) | El logo de cada negocio; no es dato de personas finales | La purga de un negocio borra el archivo (Cron Job de purga); un backup restaurado trae la ruta de vuelta y el job lo vuelve a borrar | a completar (lo del propio Storage) |
| Google Calendar | Eventos de turnos en el calendario del negocio, con texto neutro tras anonimizar | La anonimización y la purga limpian los eventos desde el Cron Job; los reintentos pendientes se retoman solos | a completar |

Cuando una persona pide el borrado de sus datos, además de la anonimización en la base hay que revisar Resend y, si
corresponde, Sentry. Una restauración no cambia eso: los sistemas externos no se restauran.
