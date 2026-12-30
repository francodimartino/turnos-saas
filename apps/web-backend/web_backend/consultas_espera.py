"""SQL de la lista de espera y de los avisos de hueco (rol `web_reservas`): todo parametrizado.

Cada sentencia corre dentro de la transacción de un negocio (`app.current_tenant_id` fijado); el `tenant_id` se repite
en cada filtro como segunda capa. Las columnas que escribe cada una son exactamente las que el rol puede escribir.

Orden de bloqueo al tomar un hueco: ficha, aviso, pedido. Anonimizar y unir bloquean en ese mismo orden.
"""

_COLUMNAS_DEL_PEDIDO = """
select l.id, l.service_id as servicio_id, s.name as servicio, l.professional_id as profesional_id,
       p.name as profesional, l.dia, l.franja, l.estado
from public.lista_espera l
join public.services s on s.id = l.service_id
left join public.professionals p on p.id = l.professional_id
where l.tenant_id = $1 and s.tenant_id = $1 and l.end_customer_id = $2
"""

# Un pedido propio, cualquiera sea su estado.
SQL_PEDIDO = _COLUMNAS_DEL_PEDIDO + "  and l.id = $3\n"

TOPE_PEDIDOS_LISTADOS = 50
# Los pedidos activos propios desde el día `$3`.
SQL_PEDIDOS_ACTIVOS = (
    _COLUMNAS_DEL_PEDIDO
    + f"  and l.estado = 'activo' and l.dia >= $3\norder by l.dia, l.created_at, l.id\nlimit {TOPE_PEDIDOS_LISTADOS}\n"
)

# Serializa las altas de un mismo buzón: sin esto dos pedidos simultáneos pasan los dos el tope de activos. El espacio
# de claves es propio (nadie que tenga bloqueada la ficha lo espera).
SQL_BLOQUEAR_ALTA = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_espera:' || $1::uuid::text || ':' || coalesce("
    "(select email_alias from public.end_customers where tenant_id = $1 and id = $2), $2::uuid::text), 0))"
)

# El mismo pedido activo de la ficha (`$4` nulo es "cualquiera").
SQL_PEDIDO_REPETIDO = """
select id from public.lista_espera
where tenant_id = $1 and end_customer_id = $2 and service_id = $3 and professional_id is not distinct from $4
  and dia = $5 and franja = $6 and estado = 'activo'
"""

# Pedidos activos desde el día `$3` de todas las fichas que comparten el buzón de esta (como el tope de turnos).
SQL_CONTAR_ACTIVOS = """
select count(*)
from public.lista_espera l
join public.end_customers e on e.tenant_id = l.tenant_id and e.id = l.end_customer_id
where l.tenant_id = $1 and e.tenant_id = $1 and l.estado = 'activo' and l.dia >= $3
  and (l.end_customer_id = $2
       or e.email_alias = (select p.email_alias from public.end_customers p where p.tenant_id = $1 and p.id = $2))
"""

# Sin filas si justo se guardó el mismo pedido (índice único de los activos).
SQL_INSERTAR_PEDIDO = """
insert into public.lista_espera (tenant_id, end_customer_id, service_id, professional_id, dia, franja)
values ($1, $2, $3, $4, $5, $6)
on conflict do nothing
returning id
"""

# Borrar un pedido es darlo de baja (el rol no tiene `delete`); la poda lo elimina después.
SQL_CANCELAR_PEDIDO = """
update public.lista_espera set estado = 'cancelado'
where tenant_id = $1 and id = $2 and end_customer_id = $3 and estado = 'activo'
returning id
"""

# El aviso de un enlace con su pedido. El token nunca llega a la base: solo su hash. El vencimiento lo decide el reloj
# de la base.
SQL_AVISO_POR_TOKEN = """
select a.id, a.lista_espera_id, a.professional_id, lower(a.time_range) as inicio, a.usado_at is not null as usado,
       a.revocado_at is null and a.vence_at > now() as vigente, l.estado, l.end_customer_id, l.service_id,
       l.professional_id as profesional_pedido
from public.avisos_hueco a
join public.lista_espera l on l.id = a.lista_espera_id and l.tenant_id = a.tenant_id
where a.tenant_id = $1 and l.tenant_id = $1 and a.token_hash = $2
"""  # noqa: S105 - es SQL, no una credencial

# `for no key update`: choca con anonimizar y unir, pero no con la clave foránea de una reserva simultánea de la misma
# persona.
SQL_BLOQUEAR_FICHA = """
select id from public.end_customers
where tenant_id = $1 and id = $2 and deleted_at is null
for no key update
"""
SQL_BLOQUEAR_AVISO = "select id from public.avisos_hueco where tenant_id = $1 and id = $2 for update"
SQL_BLOQUEAR_PEDIDO = "select id from public.lista_espera where tenant_id = $1 and id = $2 for update"

SQL_USAR_AVISO = "update public.avisos_hueco set usado_at = now() where tenant_id = $1 and id = $2 returning id"
SQL_CUMPLIR_PEDIDO = "update public.lista_espera set estado = 'cumplido' where tenant_id = $1 and id = $2 returning id"
