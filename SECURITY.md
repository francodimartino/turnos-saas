# Política de seguridad

## Cómo reportar una vulnerabilidad

Si encontraste un problema de seguridad, avisanos de forma privada. No abras un issue ni un pull request público.

1. **Canal principal:** un email a `seguridad@agendemos.ar`. Siempre está disponible.
2. **Alternativa:** el reporte privado de vulnerabilidades de GitHub (pestaña *Security* del repositorio, botón *Report a vulnerability*), si tu cuenta tiene acceso al repositorio.

Incluí lo que puedas: qué encontraste, dónde, los pasos para reproducirlo y qué impacto creés que tiene. No incluyas datos personales reales de otras personas.

El mismo contacto figura en `https://agendemos.ar/.well-known/security.txt`.

## Qué esperar

- **Respondemos en un máximo de 72 horas** para confirmar que recibimos el reporte.
- Te contamos si lo consideramos una vulnerabilidad y cómo seguimos, y te avisamos cuando esté corregido.
- Pedimos que no publiques el detalle hasta que esté corregido.

## Alcance

La web de reservas (`agendemos.ar` y su API), el panel de los negocios, el panel de administración y los servicios que los respaldan.

Fuera de alcance: ataques de denegación de servicio por volumen, ingeniería social contra personas, pruebas físicas y hallazgos sin impacto real (por ejemplo, la falta de un encabezado sin una explotación concreta).

## Recompensas

Por ahora no ofrecemos recompensa económica. Si el reporte es válido y querés, te mencionamos como quien lo encontró.

## Buenas prácticas al probar

Probá solo con cuentas y datos tuyos, no accedas a datos de otras personas más allá de lo necesario para demostrar el problema y no degrades el servicio.
