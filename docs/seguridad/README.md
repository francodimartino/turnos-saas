# Seguridad: documentación de gobierno

Este directorio describe el sistema **tal como es hoy**: qué hay desplegado, qué datos maneja, quién puede qué, cómo se
responde a un problema y qué plazos se cumplen. Se actualiza en el mismo cambio que modifica lo que describe. Las
definiciones técnicas de fondo viven en [`ARCHITECTURE.md`](../../ARCHITECTURE.md) (§3 aislamiento y perímetro, §6
observabilidad) y los pasos de despliegue en [`docs/deploy.md`](../deploy.md).

| Documento | Para qué sirve |
|---|---|
| [`diagrama.md`](diagrama.md) | Diagrama con límites de confianza, puntos de entrada y qué servicio habla con cuál. Coincide con `render.yaml` |
| [`inventario-activos.md`](inventario-activos.md) | Los servicios de Render y los proveedores externos: dueño, datos, permisos, contacto y plan de salida |
| [`mapa-datos.md`](mapa-datos.md) | Qué dato personal hay, dónde está, quién accede, a qué tercero sale y cuánto se retiene (logs y backups incluidos) |
| [`modelo-amenazas.md`](modelo-amenazas.md) | Amenazas STRIDE y casos de abuso de cada flujo crítico, con el control que las frena |
| [`plazos-correccion.md`](plazos-correccion.md) | Criticidad de cada pieza, responsable y plazos de corrección por severidad |
| [`claves.md`](claves.md) | Inventario de claves y credenciales: dónde viven, quién las rota, cada cuánto y cómo se revocan |
| [`runbook-incidentes.md`](runbook-incidentes.md) | Qué hacer ante una clave filtrada, una caída o una fuga de datos |
| [`plantillas-aviso.md`](plantillas-aviso.md) | Plantillas de aviso a las personas afectadas y a la AAIP |
| [`derechos-titulares.md`](derechos-titulares.md) | Procedimiento de acceso, rectificación y supresión, con los plazos legales |

**Responsable de todo lo de este directorio:** Franco Di Martino, dueño del producto y único operador de la
plataforma. Donde un documento dice "responsable", es él salvo que se indique otra cosa.

> **Partes legales: a revisar por un abogado.** Las plantillas de aviso, los plazos de la Ley 25.326 y toda mención a la
> Agencia de Acceso a la Información Pública (AAIP) están redactadas como punto de partida técnico y operativo. Ningún
> texto de este directorio es asesoramiento legal.

## Cómo se mantiene al día

- Un test (`tests/test_documentacion_seguridad.py`) cruza `render.yaml` con el diagrama, el inventario y el inventario
  de claves: si se agrega, renombra o quita un servicio o una variable secreta sin actualizar estos documentos, falla.
- El día del deploy se revisan el diagrama y el inventario contra lo que muestran Render, Vercel, Cloudflare y la
  facturación de cada proveedor.
- Una vez por trimestre, y después de cualquier incidente, se repasa el modelo de amenazas, el inventario de claves y
  los plazos de retención.
