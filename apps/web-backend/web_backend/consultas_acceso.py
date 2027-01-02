"""SQL del acceso de clientes por código (rol `web_reservas`): todo parametrizado, nunca armado con texto del cliente.

Cada sentencia corre dentro de la transacción de un negocio (`app.current_tenant_id` fijado), así que la RLS limita todo
a ese negocio; el `tenant_id` se repite en cada filtro como segunda capa. Los vencimientos y las marcas de tiempo se
calculan con el reloj de la base (`now()`): los checks de `codigos_web` y `sesiones_web` comparan contra su
`created_at`, y un reloj del servicio adelantado violaría el límite de vigencia. Las columnas que escribe cada
sentencia son exactamente las que el rol puede escribir (ver las migraciones de grants).
"""

# Vigencias fijadas por la base (checks de `codigos_web` y `sesiones_web`): este es el único lugar donde viven.
VIGENCIA_CODIGO = "10 minutes"
VIGENCIA_SESION = "30 days"  # máximo absoluto, desde que se creó
INACTIVIDAD_SESION = "14 days"  # sin uso (`sesion_web_vigente` de la base repite las dos; un test las compara)
# Ventana de los topes de pedidos de código. La base conserva los códigos una hora desde su creación justamente para
# que estos conteos sigan viéndolos aunque ya hayan vencido.
VENTANA_TOPES = "1 hour"
# El tope por email de un negocio cuenta en una ventana más corta. No es un máximo del bloqueo ajeno: se renueva
# mientras sigan los pedidos (`acceso`).
VENTANA_EMAIL = "15 minutes"

# Un pedido nace pendiente (sin `activado_at`) y se activa solo cuando el email salió bien: el canje solo mira códigos
# activados, así que el anterior vale hasta entonces. Para el tope por email cuentan los activados y los pendientes de
# los últimos dos minutos (un envío en curso: sin eso, pedidos simultáneos pasarían todos el tope); un pendiente más
# viejo o abandonado (`usado_at` puesto al fallar el envío) no cuenta. Para el tope por IP cuenta todo pedido.

# Serializa los pedidos que comparten un tope: se toma un lock por (negocio, email) y, si hay IP, otro por
# (negocio, IP), siempre en ese orden y siempre antes de contar. Sin el del email, dos pedidos simultáneos del
# mismo email podrían pasar los dos el tope; sin el de la IP, lo mismo con emails distintos desde una IP. Los locks
# se sueltan solos al terminar la transacción; el orden fijo evita el deadlock. Las claves llevan el prefijo
# `email:` o `ip:`.
SQL_BLOQUEAR_PEDIDOS = "select pg_advisory_xact_lock(hashtextextended($1, 0))"
# Como el anterior, sin esperar: `false` si otra transacción lo tiene.
SQL_INTENTAR_BLOQUEO = "select pg_try_advisory_xact_lock(hashtextextended($1, 0))"

# Segundos que faltan (la ventana es `VENTANA_EMAIL`) para que el pedido que deja el conteo por debajo del tope salga de
# la ventana, o ninguna fila si todavía hay lugar. `$3` es el tope: de los pedidos de la ventana, del más nuevo al más
# viejo, el que está en la posición `$3` es el último que tiene que vencer para que se pueda pedir otro. Cuenta por
# el buzón de fondo (`$2`, el
# HMAC del email sin alias) y, para los pedidos anteriores a esa columna (sin `alias_hash`), por el HMAC del email
# exacto (`$4`). Son dos ramas disjuntas (con y sin `alias_hash`) que se combinan en lugar de un `or`: así cada una
# recorre su propio índice (`codigos_web_alias_idx` y `codigos_web_email_idx`) y se queda con los `$3` más nuevos.
SQL_ESPERA_TOPE_EMAIL = """
select greatest(1, ceil(extract(epoch from (created_at + interval '15 minutes' - now()))))::int as espera_seg
from (
  (select created_at from public.codigos_web
   where tenant_id = $1 and alias_hash = $2 and created_at > now() - interval '15 minutes'
     and (activado_at is not null or (usado_at is null and created_at > now() - interval '2 minutes'))
   order by created_at desc
   limit $3::int)
  union all
  (select created_at from public.codigos_web
   where tenant_id = $1 and alias_hash is null and email_hash = $4 and created_at > now() - interval '15 minutes'
     and (activado_at is not null or (usado_at is null and created_at > now() - interval '2 minutes'))
   order by created_at desc
   limit $3::int)
) as pedidos
order by created_at desc
offset ($3::int - 1)
limit 1
"""

SQL_ESPERA_TOPE_IP = """
select greatest(1, ceil(extract(epoch from (created_at + interval '1 hour' - now()))))::int as espera_seg
from public.codigos_web
where tenant_id = $1 and ip_hash = $2 and created_at > now() - interval '1 hour'
order by created_at desc
offset ($3::int - 1)
limit 1
"""

# Tope general por email, sumando todos los negocios. Lo único que la web puede hacer con ese registro (que no es de
# ningún negocio y no puede leer) es llamar a esta función: cuenta los pedidos de la última hora de un HMAC del email
# sin el negocio y, si hay lugar, registra el nuevo. Devuelve solo si se admitió y cuántos segundos esperar. Se llama
# después de los dos topes por negocio y de sus locks, y es lo último que toma un lock (el suyo, `global:` dentro de la
# función): el orden fijo (email, IP, global) no puede cerrar un ciclo con los demás pedidos. Un pedido que ya pasó por
# acá y falla después termina con la transacción y no deja nada. La misma función cuenta el tope del servicio entero con
# una clave fija (`acceso.hash_servicio`), y el del email con una clave por período de 15 minutos.
SQL_TOPE_GLOBAL_EMAIL = "select admitido, espera_seg from public.registrar_pedido_codigo_global($1, $2)"

# Tope de intentos fallidos al canjear un código, por IP. `fallos_codigo_web` tiene una fila por canje rechazado (haya o
# no un código pedido: la respuesta no puede revelarlo). El canje toma un lock por (negocio, IP), con el prefijo
# `fallos:` (otro espacio de claves que el de los pedidos, que no se toma nunca en la misma transacción), antes de
# contar y de escribir: sin él, canjes simultáneos de una IP pasarían todos el tope. El lock se toma antes que la fila
# del código (`SQL_ULTIMO_CODIGO`) y ningún otro camino toma esa fila y después ese lock, así que no hay ciclo.
# Primer conteo, sobre el código vigente de un email: los fallos de la IP sobre ese email desde que se pidió el último
# código (un código nuevo le devuelve los intentos a quien se equivocó; sin código pedido cuentan los de la hora).
# Segundo, por hora y negocio sumando todos los emails. Como los de los pedidos, devuelven los segundos que faltan para
# que el fallo que deja el conteo por debajo del tope salga de la ventana, o ninguna fila si todavía hay lugar. `$4` y
# `$3` son los topes.
SQL_ESPERA_TOPE_FALLOS_CODIGO = """
select greatest(1, ceil(extract(epoch from (f.created_at + interval '1 hour' - now()))))::int as espera_seg
from public.fallos_codigo_web f
where f.tenant_id = $1 and f.email_hash = $2 and f.ip_hash = $3 and f.created_at > now() - interval '1 hour'
  and f.created_at >= coalesce(
    (select max(c.created_at) from public.codigos_web c
     where c.tenant_id = $1 and c.email_hash = $2 and c.activado_at is not null),
    '-infinity')
order by f.created_at desc
offset ($4::int - 1)
limit 1
"""

SQL_ESPERA_TOPE_FALLOS_HORA = """
select greatest(1, ceil(extract(epoch from (created_at + interval '1 hour' - now()))))::int as espera_seg
from public.fallos_codigo_web
where tenant_id = $1 and ip_hash = $2 and created_at > now() - interval '1 hour'
order by created_at desc
offset ($3::int - 1)
limit 1
"""

SQL_REGISTRAR_FALLO = """
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
values ($1, $2, $3)
returning id
"""

# La ficha de un email, si el negocio ya la tiene (el email es único por negocio sin distinguir mayúsculas).
SQL_FICHA_POR_EMAIL = """
select id from public.end_customers
where tenant_id = $1 and lower(email) = $2 and deleted_at is null
"""

SQL_INSERTAR_CODIGO = """
insert into public.codigos_web (tenant_id, email_hash, codigo_hash, expira_at, ip_hash, end_customer_id, alias_hash)
values ($1, $2, $3, now() + interval '10 minutes', $4, $5, $6)
returning id
"""

# El código más reciente pedido para ese email, bloqueado hasta el fin de la transacción: dos verificaciones en paralelo
# no pueden gastar el mismo intento ni usar el código dos veces. `vencido`, `usado` e `intentos` los decide la base.
SQL_ULTIMO_CODIGO = """
select id, codigo_hash, intentos, expira_at <= now() as vencido, usado_at is not null as usado, end_customer_id
from public.codigos_web
where tenant_id = $1 and email_hash = $2 and activado_at is not null
order by activado_at desc
limit 1
for update
"""

# Activa el pedido cuyo email salió bien: desde ahí es el código vigente del email. Una sola vez, y nunca uno
# abandonado.
SQL_ACTIVAR_CODIGO = """
update public.codigos_web set activado_at = now()
where id = $1 and tenant_id = $2 and activado_at is null and usado_at is null
returning id
"""

# Abandona el pedido cuyo envío falló, para que no ocupe un lugar del tope por email los dos minutos siguientes. Es solo
# una mejora: aunque no se llegue a ejecutar, el pedido nunca se activa y el código anterior sigue valiendo.
SQL_ABANDONAR_CODIGO = """
update public.codigos_web set usado_at = now()
where id = $1 and tenant_id = $2 and activado_at is null and usado_at is null
returning id
"""

SQL_SUMAR_INTENTO = """
update public.codigos_web set intentos = intentos + 1
where id = $1 and tenant_id = $2 and intentos < $3
returning intentos
"""

SQL_USAR_CODIGO = """
update public.codigos_web set usado_at = now()
where id = $1 and tenant_id = $2 and usado_at is null
returning id
"""

# Alta de la ficha la primera vez que alguien verifica su email en el negocio. La carrera entre dos verificaciones del
# mismo email la resuelve el índice único: la que pierde no inserta nada y vuelve a buscar la ficha.
SQL_CREAR_FICHA = """
insert into public.end_customers (tenant_id, email)
values ($1, $2)
on conflict (tenant_id, lower(email)) where email is not null do nothing
returning id
"""

# El email verificado queda como canal de la ficha. Si ya existía para esa ficha, solo se completa la verificación.
SQL_VERIFICAR_CANAL_EMAIL = """
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
values ($1, $2, 'email', $3, now())
on conflict (tenant_id, canal, identificador) do update
  set verificado_at = coalesce(public.canales_cliente.verificado_at, excluded.verificado_at)
  where public.canales_cliente.end_customer_id = excluded.end_customer_id
returning id
"""

SQL_CREAR_SESION = f"""
insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at)
values ($1, $2, $3, now() + interval '{VIGENCIA_SESION}')
returning id
"""  # noqa: S608 - solo constantes del módulo, nunca texto del cliente

# Una sesión vale si no está revocada, no venció y se cumplen las dos duraciones: menos de 14 días sin uso y menos de 30
# días desde que se creó (`sesion_web_vigente` de la base es la única definición). Se busca por el hash del token y el
# negocio de la ruta: un token de otro negocio no se encuentra. `expira_en_seg` es lo que falta para el tope absoluto,
# `verificada_hace_seg` cuánto pasó desde el último código verificado de la sesión (el del ingreso o el de la última
# re-autenticación) y `renovar` si el último uso tiene más de una hora (entonces se registra de nuevo). Todo con el
# reloj de la base.
SQL_SESION_VIGENTE = f"""
select id, end_customer_id,
       floor(extract(epoch from (least(expira_at, created_at + interval '{VIGENCIA_SESION}') - now())))::int
         as expira_en_seg,
       floor(extract(epoch from (now() - codigo_verificado_at)))::int as verificada_hace_seg,
       ultimo_uso_at < now() - interval '1 hour' as renovar
from public.sesiones_web
where tenant_id = $1 and token_hash = $2
  and public.sesion_web_vigente(created_at, ultimo_uso_at, expira_at, revocada_at)
"""  # noqa: S608 - solo constantes del módulo, nunca texto del cliente

# Registra el uso de la sesión. A lo sumo una vez por hora: la condición evita escribir (y bloquear la fila) en cada
# lectura y, si dos lecturas simultáneas la renuevan a la vez, la segunda no cambia nada.
SQL_RENOVAR_USO_SESION = """
update public.sesiones_web set ultimo_uso_at = now()
where id = $1 and tenant_id = $2 and revocada_at is null and ultimo_uso_at < now() - interval '1 hour'
"""

SQL_REVOCAR_SESION = """
update public.sesiones_web set revocada_at = now()
where id = $1 and tenant_id = $2 and revocada_at is null
returning id
"""

# Quién actúa en el resto de la transacción (`audit_log.actor_id`), cuando recién se conoce la ficha.
SQL_FIJAR_ACTOR = "select set_config('app.current_actor_id', $1, true)"
