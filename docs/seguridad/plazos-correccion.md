# Criticidad, responsables y plazos de corrección

## Responsable

**Franco Di Martino** es el responsable de recibir, clasificar y corregir cualquier problema de seguridad, y de decidir
cuándo se avisa a terceros. Hasta que haya más personas, no hay suplente: si Franco no está disponible, los plazos se
cuentan igual y el incumplimiento se registra con su motivo.

El canal de reporte es `seguridad@agendemos.ar` (ver [`SECURITY.md`](../../SECURITY.md)): se confirma la recepción en un
máximo de **72 horas**.

## Plazos por severidad

El plazo corre desde que el problema se **confirma** (no desde que se reporta) hasta que la corrección está
**desplegada en producción**, o hasta que se aplica una mitigación que corta la explotación.

| Severidad | Plazo de corrección | Qué significa | Ejemplos |
|---|---|---|---|
| Crítica | **48 horas** | Se puede explotar hoy y expone datos de personas, permite tomar cuentas o entrar a la plataforma, o rompe el aislamiento entre negocios | Un negocio lee los datos de otro; una clave filtrada con acceso a datos; una ruta de administración sin autenticación |
| Alta | **7 días** | Se puede explotar con condiciones (una cuenta, una sesión robada, un paso previo) o debilita una defensa que protege datos | Una acción crítica sin reautenticación; un tope anti-abuso que se esquiva; una dependencia con vulnerabilidad conocida que sí se usa |
| Media | **30 días** | Debilita la defensa en profundidad o la visibilidad sin una explotación directa | Un encabezado de seguridad que falta; un log con más detalle del necesario; documentación de seguridad desactualizada |
| Baja | Próxima iteración | Mejora sin riesgo concreto | Endurecimientos opcionales |

Reglas:

1. **Una mitigación vale como corrección inicial.** Si el arreglo definitivo tarda más, se aplica de inmediato algo que
   corte el riesgo (suspender el negocio afectado, apagar la ruta, rotar la clave) y el definitivo se agenda con su
   propio plazo, que corre desde ahí.
2. **La severidad la fija Franco al confirmar** y se puede subir, nunca bajar sin dejar escrito el motivo. Ante la duda
   entre dos niveles, se aplica el más alto.
3. **Toda corrección lleva un test** que reproduce el problema y falla sin ella, y pasa por el mismo CI que cualquier
   cambio. Una crítica no se despliega sin ese test salvo que el corte inmediato lo impida; el test se agrega después en
   el plazo de la severidad alta.
4. **Dependencias:** una vulnerabilidad en una dependencia se clasifica por si el código usa la parte afectada. Si no
   hay arreglo publicado, se aplica la mitigación posible y se revisa cada semana hasta que lo haya.
5. **Registro.** Cada problema deja una línea en el registro de seguridad que lleva Franco, fuera del repositorio si
   contiene detalles explotables: fecha de reporte, de confirmación, severidad, fecha de corrección y causa. Los incumplimientos de plazo se anotan
   con el motivo.
6. **Aviso al reportante** cuando se corrige, y a las personas afectadas si hubo exposición de datos (ver
   [`runbook-incidentes.md`](runbook-incidentes.md) y [`plantillas-aviso.md`](plantillas-aviso.md)).

## Criticidad de cada pieza

Define cuánto importa cada servicio y cuánto se tolera que esté caído. Sirve para ordenar la atención ante varios
problemas a la vez.

| Pieza | Criticidad | Por qué | Caída tolerable |
|---|---|---|---|
| Base de datos (Supabase) | Máxima | Todo depende de ella y guarda todos los datos | Minutos; más de una hora es incidente |
| `turnos-web-backend` | Alta | Es la puerta pública de las reservas | Pocos minutos |
| `turnos-bot` | Alta | Telegram reintenta el webhook, pero el cliente espera respuesta | Pocos minutos |
| `turnos-enviador` | Alta | Sin él no hay avisos; las filas quedan pendientes y se retoman | Horas, sin pérdida |
| `turnos-dashboard-backend` | Media | Lo usa el personal del negocio; el negocio puede operar por otro lado un rato | Horas |
| `turnos-admin-backend` | Media | Solo lo usa Franco | Un día |
| `turnos-job-purga` | Media | El borrado de datos vencidos se atrasa pero no se pierde; se retoma | Un día |
| `turnos-job-vencimiento` | Media | Los turnos pendientes quedan sin vencer un rato | Horas |
| Backup externo (previsto: el workflow del backup externo está deshabilitado y hoy no existe) | Alta | Cuando exista, será la única copia fuera de Supabase. Hasta entonces, no tener ninguna es un riesgo abierto | Una vez habilitado: una noche sin copia es aceptable; tres seguidas son incidente |
| Frontends (Vercel) | Media | Son estáticos y se vuelven a publicar | Horas |
