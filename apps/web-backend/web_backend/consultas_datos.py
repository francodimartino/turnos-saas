"""SQL de los datos propios de la persona (rol `web_reservas`): todo parametrizado, nunca armado con texto del cliente.

Corre dentro de la transacción de un negocio (`app.current_tenant_id` fijado), así que la RLS limita todo a ese negocio;
el `tenant_id` y el id de la ficha se repiten en cada filtro como segunda capa. Las columnas que lee y escribe cada
sentencia son exactamente las que el rol puede leer y escribir (ver las migraciones de grants).
"""

# Los datos de la propia ficha, solo las columnas que se muestran. Una ficha anonimizada ya no se devuelve.
SQL_DATOS_PROPIOS = """
select name as nombre, phone as telefono, email, politica_version, politica_aceptada_at
from public.end_customers
where tenant_id = $1 and id = $2 and deleted_at is null
"""

# Solo el email de la ficha de la sesión, para mostrarlo enmascarado (`GET /sesion`).
# Una ficha anonimizada no se devuelve.
SQL_EMAIL_PROPIO = """
select email
from public.end_customers
where tenant_id = $1 and id = $2 and deleted_at is null
"""

# Los canales de la ficha (el email verificado de la web y, si los tiene, los de chat), del más antiguo al más nuevo.
SQL_CANALES_PROPIOS = """
select canal, identificador, verificado_at is not null as verificado
from public.canales_cliente
where tenant_id = $1 and end_customer_id = $2
order by created_at, id
"""

# Anonimiza la ficha con la función de la base: deriva el actor `web` del rol, exige el contexto del negocio, deja
# en blanco los datos, borra canales, sesiones y códigos ligados a la ficha, cancela los turnos pendientes futuros y
# deja la constancia en `audit_log` sin los valores originales.
SQL_ANONIMIZAR = "select public.anonymize_end_customer($1)"

# Toma la fila de la sesión que pide el borrado y no la suelta hasta el final de la transacción. Dos borrados
# simultáneos con la misma sesión se ordenan acá: el segundo espera al primero y, cuando éste termina (la sesión
# desaparece con la ficha), no encuentra la fila y responde 401 en vez de repetir la anonimización.
SQL_BLOQUEAR_SESION = """
select id from public.sesiones_web
where id = $1 and tenant_id = $2 and revocada_at is null
for update
"""

# Los turnos de la ficha que tienen o pueden tener un evento en Google Calendar con el nombre de la persona: con el id
# guardado, o confirmados sin id guardado (una creación pudo haber llegado a Google sin que se guardara su id). Al
# borrar sus datos, el servicio enviador reescribe cada uno anonimizado. Se leen antes de anonimizar, con el contexto
# del negocio y el negocio explícito además de la RLS. Se leen por lotes ordenados por id: $3 es el último id ya
# leído (el uuid nulo para empezar) y $4 el tamaño del lote; así ningún turno queda afuera ni se repite.
SQL_TURNOS_CON_EVENTO = """
select id from public.bookings
where tenant_id = $1 and end_customer_id = $2 and id > $3
  and (google_calendar_event_id is not null or status = 'confirmed')
order by id
limit $4
"""

# Tamaño de cada lote de `SQL_TURNOS_CON_EVENTO`.
LOTE_TURNOS_CON_EVENTO = 500

# La persona acaba de verificar un código nuevo: la sesión pasa a tener una verificación de ahora (reloj de la base).
SQL_MARCAR_VERIFICACION = """
update public.sesiones_web set codigo_verificado_at = now()
where id = $1 and tenant_id = $2 and revocada_at is null
returning id
"""

# Al verificar un email, los códigos que se pidieron para él antes de que existiera la ficha pasan a estar ligados a
# ella: así el borrado de la ficha también los borra. Devuelve cuántos ligó.
SQL_VINCULAR_CODIGOS = """
with ligados as (
  update public.codigos_web set end_customer_id = $3
  where tenant_id = $1 and email_hash = $2 and end_customer_id is null
  returning id
)
select count(*)::int from ligados
"""

# Los pedidos de la lista de espera de la ficha, en cualquier estado (se borran solos 30 días después de su fecha).
TOPE_PEDIDOS_PROPIOS = 200
SQL_PEDIDOS_PROPIOS = f"""
select l.id, l.service_id as servicio_id, s.name as servicio, l.professional_id as profesional_id,
       p.name as profesional, l.dia, l.franja, l.estado
from public.lista_espera l
join public.services s on s.id = l.service_id
left join public.professionals p on p.id = l.professional_id
where l.tenant_id = $1 and s.tenant_id = $1 and l.end_customer_id = $2
order by l.dia, l.created_at, l.id
limit {TOPE_PEDIDOS_PROPIOS}
"""  # noqa: S608 - el tope es una constante del módulo

# --- Editar los propios datos -------------------------------------------------------------------------------------

# La ficha de la sesión, bloqueada hasta el fin de la transacción para que dos ediciones no se pisen.
SQL_FICHA_PARA_EDITAR = """
select name as nombre, phone as telefono, email
from public.end_customers
where tenant_id = $1 and id = $2 and deleted_at is null
for update
"""

# Cambia solo lo que se mandó (un nulo deja la columna como está).
SQL_EDITAR_NOMBRE_TELEFONO = """
update public.end_customers
set name = coalesce($3::text, name), phone = coalesce($4::text, phone)
where tenant_id = $1 and id = $2 and deleted_at is null
"""

# Si el email ya es de otra ficha del negocio, en la columna o como canal. Solo dice que sí o que no.
SQL_EMAIL_DE_OTRA_FICHA = """
select 1 as ocupado from public.end_customers
where tenant_id = $1 and lower(email) = $3 and id <> $2
union all
select 1 from public.canales_cliente
where tenant_id = $1 and canal = 'email' and identificador = $3 and end_customer_id <> $2
limit 1
"""

SQL_CAMBIAR_EMAIL = """
update public.end_customers set email = $3
where tenant_id = $1 and id = $2 and deleted_at is null
"""

# Al cambiar el email no sobrevive ninguna sesión ni código pendiente de la ficha. La base ya borra las sesiones cuando
# había un email anterior (`cierra_acceso_al_cambiar_email`); esto cubre también a la ficha que no tenía.
SQL_REVOCAR_SESIONES_DE_FICHA = """
update public.sesiones_web set revocada_at = now()
where tenant_id = $1 and end_customer_id = $2 and revocada_at is null
"""

SQL_DESCARTAR_CODIGOS_DE_FICHA = """
update public.codigos_web set usado_at = now()
where tenant_id = $1 and end_customer_id = $2 and usado_at is null
"""
