-- Artículo de cada servicio (un, una, unos o unas), para escribir su nombre en una frase con el género y el número que
-- corresponden («una depilación», «unos reflejos»). Los servicios existentes quedan en 'un'. Es solo texto para mostrar:
-- nada une, filtra ni decide por él. No cambia permisos ni policies (los grants de services son de tabla), no es un dato
-- personal (la anonimización y la purga no lo tocan de forma distinta del resto del servicio).
--
-- No es destructiva. Cómo volver atrás: alter table public.services drop column article;

alter table public.services
  add column article text not null default 'un'
    constraint services_article_check check (article in ('un', 'una', 'unos', 'unas'));
