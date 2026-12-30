-- Retira cuenta_tiene_otro_negocio: sostenía el rechazo transitorio del alta de una cuenta que ya estaba en otro
-- negocio. Una misma cuenta ya puede ser staff y owner de varios (ARCHITECTURE.md §2.7) y nada la llama. El candado
-- por cuenta que tomaba lo siguen tomando las altas y la purga en su propia consulta ('cuenta_staff:<id>').
--
-- No es destructiva: solo borra una función de lectura, sin tocar datos ni tablas. Cómo volver atrás: volver a crearla
-- con sus privilegios como en 20260103005400_multi_negocio_tenant_users.sql.

drop function public.cuenta_tiene_otro_negocio(uuid, uuid);
