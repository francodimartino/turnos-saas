-- Un canal de Telegram solo puede existir verificado (§2.12). Hasta ahora el negocio podía declarar un Telegram sin
-- verificar y el bot lo "adoptaba" cuando alguien escribía desde ese identificador: quien conociera el id de otra
-- persona podía quedarse con su ficha. Desde ahora esa fila no puede existir: la base la rechaza al insertar y al
-- actualizar, para cualquier rol, función o vía de escritura (una restricción CHECK de la propia tabla, no una regla
-- de la aplicación).
--
-- Qué hace con los datos existentes: NADA. No borra ni migra filas. Antes de agregar la restricción comprueba que no
-- haya canales de Telegram sin verificar y, si los hubiera, se detiene con un error que dice cuántos son y no cambia
-- nada. Hoy la base no tiene filas así (el bot siempre crea el canal verificado y no hay un alta que declare Telegram
-- desde el panel ni desde la web), así que la comprobación pasa. Si en algún entorno apareciera alguna, resolverla es
-- una decisión de datos (verificarla a mano si la persona ya escribió, o borrarla): una migración destructiva que se
-- confirma aparte, nunca de forma implícita en esta.
--
-- Email y WhatsApp declarados sin verificar siguen permitidos. Mover un canal verificado entre fichas (unir fichas) no
-- cambia verificado_at y sigue funcionando. No agrega ni redefine funciones.

do $$
declare
  v_sin_verificar bigint;
begin
  select count(*) into v_sin_verificar
    from public.canales_cliente cc
   where cc.canal = 'telegram' and cc.verificado_at is null;
  if v_sin_verificar > 0 then
    raise exception 'hay % canal(es) de Telegram sin verificar en canales_cliente: resolvelos (verificarlos o borrarlos con confirmación) antes de aplicar esta migración; no se cambió nada', v_sin_verificar
      using errcode = 'check_violation';
  end if;
end
$$;

alter table public.canales_cliente
  add constraint canales_cliente_telegram_verificado
  check (canal <> 'telegram' or verificado_at is not null);
