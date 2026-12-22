"""Inventario de privilegios efectivos por rol y objeto, generado desde la base y versionado en
`supabase/inventario_privilegios.txt`.

Cada línea es `rol | tipo | objeto | privilegios`, ordenada. Los privilegios son los efectivos: incluyen lo que el rol
hereda de otros roles y de PUBLIC (se consultan con las funciones `has_*_privilege`). Tipos de línea: `atributos`
(LOGIN, SUPERUSER, BYPASSRLS...), `miembro_de` (todos los roles de los que es miembro, directa o indirectamente),
`esquema`, `tabla` (privilegios de tabla; incluye vistas), `columnas` (privilegios solo por columna), `secuencia` y
`funcion` (solo el esquema public). Los roles son los de la aplicación (todos menos los del sistema y los de Supabase)
más anon, authenticated, service_role y supabase_auth_admin, que también tocan lo de public.

Cualquier cambio de privilegios (una migración nueva, un grant) cambia este archivo: la diferencia es la revisión de
seguridad. El test de integración `tests/integracion/test_inventario_contra_la_base.py` falla en el CI si difiere.

Uso (necesita `DATABASE_URL` apuntando a una base con las migraciones aplicadas, p. ej. `supabase start`):
    python scripts/inventario_privilegios.py              # reescribe supabase/inventario_privilegios.txt
    python scripts/inventario_privilegios.py --verificar  # no escribe; código 1 si el archivo difiere de la base

Código de salida: 0 si todo bien, 1 si hay diferencias, 2 si falta `DATABASE_URL`.
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import os
import sys
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = RAIZ / "supabase" / "inventario_privilegios.txt"

# Patrones de LIKE de los roles que no son de la aplicación. Misma lista (y mismos motivos) que `roles_ajenos` de
# supabase/tests/turnos_93_auditoria_catalogo.sql; `tests/test_inventario_privilegios.py` verifica que coincidan.
ROLES_AJENOS = (
    "postgres",
    "pg\\_%",
    "supabase\\_%",
    "cli\\_login\\_%",
    "anon",
    "authenticated",
    "service_role",
    "authenticator",
    "dashboard_user",
    "pgbouncer",
    "pgsodium\\_%",
)
# Roles ajenos a la app que igual figuran en el inventario porque tocan objetos de public.
ROLES_DE_SUPABASE_INCLUIDOS = ("anon", "authenticated", "service_role", "supabase_auth_admin")

ENCABEZADO = (
    "# Inventario de privilegios efectivos por rol (incluye lo heredado de otros roles y de PUBLIC).\n"
    "# Generado por scripts/inventario_privilegios.py; no se edita a mano.\n"
    "# Formato: rol | tipo | objeto | privilegios\n"
)

_SQL = """
with roles as (
  select r.oid, r.rolname::text as rol
    from pg_roles r
   where r.rolname = any($2::text[])
      or not exists (select 1 from unnest($1::text[]) p where r.rolname like p)
),
ascendientes as (
  with recursive c(rol, ascendiente) as (
    select m.member, m.roleid from pg_auth_members m
    union
    select c.rol, m.roleid from c join pg_auth_members m on m.member = c.ascendiente
  )
  select rol, ascendiente from c
),
columnas as (
  select r.rol, c.relname::text as tabla,
         p.p || '(' || string_agg(a.attname, ',' order by a.attname collate "C") || ')' as priv
    from roles r
   cross join pg_class c
   cross join (values ('INSERT'), ('REFERENCES'), ('SELECT'), ('UPDATE')) p(p)
    join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'f')
     and not has_table_privilege(r.oid, c.oid, p.p)
     and has_column_privilege(r.oid, c.oid, a.attnum, p.p)
   group by r.rol, c.relname, p.p
)
select rol, tipo, objeto, priv from (
  select r.rol, 'atributos' as tipo, '-' as objeto,
         concat_ws(',',
           case when o.rolcanlogin then 'LOGIN' else 'NOLOGIN' end,
           case when o.rolsuper then 'SUPERUSER' else 'NOSUPERUSER' end,
           case when o.rolbypassrls then 'BYPASSRLS' else 'NOBYPASSRLS' end,
           case when o.rolcreaterole then 'CREATEROLE' else 'NOCREATEROLE' end,
           case when o.rolcreatedb then 'CREATEDB' else 'NOCREATEDB' end,
           case when o.rolreplication then 'REPLICATION' else 'NOREPLICATION' end,
           case when o.rolinherit then 'INHERIT' else 'NOINHERIT' end) as priv
    from roles r join pg_roles o on o.oid = r.oid
  union all
  select r.rol, 'miembro_de', a.rolname::text, ''
    from roles r join ascendientes s on s.rol = r.oid join pg_roles a on a.oid = s.ascendiente
  union all
  select r.rol, 'esquema', 'public', string_agg(p.p, ',' order by p.p)
    from roles r cross join (values ('CREATE'), ('USAGE')) p(p)
   where has_schema_privilege(r.oid, 'public'::regnamespace::oid, p.p)
   group by r.rol
  union all
  select r.rol, 'tabla', 'public.' || c.relname::text, string_agg(p.p, ',' order by p.p)
    from roles r
   cross join pg_class c
   cross join (values ('DELETE'), ('INSERT'), ('REFERENCES'), ('SELECT'), ('TRIGGER'), ('TRUNCATE'), ('UPDATE')) p(p)
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'f')
     and has_table_privilege(r.oid, c.oid, p.p)
   group by r.rol, c.relname
  union all
  select k.rol, 'columnas', 'public.' || k.tabla, string_agg(k.priv, '; ' order by k.priv collate "C")
    from columnas k group by k.rol, k.tabla
  union all
  select r.rol, 'secuencia', 'public.' || c.relname::text, string_agg(p.p, ',' order by p.p)
    from roles r
   cross join pg_class c
   cross join (values ('SELECT'), ('UPDATE'), ('USAGE')) p(p)
   where c.relnamespace = 'public'::regnamespace and c.relkind = 'S'
     and has_sequence_privilege(r.oid, c.oid, p.p)
   group by r.rol, c.relname
  union all
  select r.rol, 'funcion', 'public.' || f.proname::text || '(' || pg_get_function_identity_arguments(f.oid) || ')',
         'EXECUTE'
    from roles r
   cross join pg_proc f
   where f.pronamespace = 'public'::regnamespace
     and has_function_privilege(r.oid, f.oid, 'EXECUTE')
     and not exists (select 1 from pg_depend d
                      where d.classid = 'pg_proc'::regclass and d.objid = f.oid and d.deptype = 'e')
) x
order by rol collate "C", tipo collate "C", objeto collate "C"
"""


def dar_formato(filas: list[tuple[str, str, str, str]] | list[Any]) -> str:
    """Texto del inventario a partir de las filas (rol, tipo, objeto, privilegios); ordenado y con salto final."""
    lineas = sorted(f"{rol} | {tipo} | {objeto} | {priv}".rstrip() for rol, tipo, objeto, priv in filas)
    return ENCABEZADO + "".join(f"{x}\n" for x in lineas)


def comparar(esperado: str, actual: str) -> str:
    """Diferencias en formato diff unificado (`-` versionado, `+` base); cadena vacía si los textos son iguales."""
    if esperado == actual:
        return ""
    diff = difflib.unified_diff(
        esperado.splitlines(keepends=True),
        actual.splitlines(keepends=True),
        fromfile="versionado",
        tofile="base",
        n=0,
    )
    texto = "".join(x if x.endswith("\n") else x + "\n\\ sin salto de línea final\n" for x in diff)
    return texto or "difieren los saltos de línea finales\n"


async def generar(conexion: Any) -> str:
    """Inventario actual de la base a la que apunta la conexión asyncpg."""
    filas = await conexion.fetch(_SQL, list(ROLES_AJENOS), list(ROLES_DE_SUPABASE_INCLUIDOS))
    return dar_formato([(f["rol"], f["tipo"], f["objeto"], f["priv"]) for f in filas])


async def _generar_desde_url(url: str) -> str:
    import asyncpg

    conexion = await asyncpg.connect(url)
    try:
        return await generar(conexion)
    finally:
        await conexion.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--verificar", action="store_true", help="no escribe: falla si el archivo difiere de la base")
    args = parser.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("Falta DATABASE_URL (base con las migraciones aplicadas).", file=sys.stderr)
        return 2
    actual = asyncio.run(_generar_desde_url(url))
    if args.verificar:
        versionado = ARCHIVO.read_text(encoding="utf-8") if ARCHIVO.exists() else ""
        diferencias = comparar(versionado, actual)
        if diferencias:
            print(diferencias, file=sys.stderr)
            print(
                "El inventario de privilegios cambió. Si es intencional: python scripts/inventario_privilegios.py "
                "y commitealo junto con la migración.",
                file=sys.stderr,
            )
            return 1
        print("Inventario de privilegios al día.")
        return 0
    ARCHIVO.write_text(actual, encoding="utf-8", newline="\n")
    print(f"Escrito {ARCHIVO.relative_to(RAIZ).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
