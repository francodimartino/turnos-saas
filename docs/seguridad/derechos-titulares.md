# Acceso, rectificación y supresión de datos

Procedimiento para atender los derechos de las personas sobre sus datos (Ley 25.326, arts. 14 a 16). Responsable:
**Franco Di Martino**. Canal: `seguridad@agendemos.ar` y, para quien reserva, la sección "Mis datos" de la página de
reservas del negocio.

> **A revisar por un abogado.** Los plazos y los artículos de esta página resumen la Ley 25.326 y su decreto
> reglamentario 1558/2001 tal como los entiende el equipo técnico. Un abogado los confirma antes de publicarlos o
> citarlos a una persona. En particular: el papel de cada parte (cada negocio decide para qué usa los datos de sus
> clientes; Agendemos los procesa por su cuenta), y qué hacer ante un pedido que llega al lugar equivocado.

## Plazos legales

| Derecho | Qué es | Plazo máximo | Artículo |
|---|---|---|---|
| Acceso | Saber qué datos se guardan y de dónde salieron | **10 días corridos** desde el pedido | 14 |
| Rectificación | Corregir datos inexactos | **5 días hábiles** desde el pedido | 16 |
| Actualización | Poner al día datos desactualizados | **5 días hábiles** desde el pedido | 16 |
| Supresión | Borrar los datos que ya no corresponde guardar | **5 días hábiles** desde el pedido | 16 |

El acceso es gratuito y se puede ejercer a intervalos no menores a seis meses, salvo interés legítimo. Vencido el plazo,
la persona puede reclamar ante la AAIP, por lo que **el plazo interno es la mitad**: 5 días corridos para acceso y
2 días hábiles para el resto.

## Quién resuelve qué

| Quién pide | Dónde | Cómo se resuelve |
|---|---|---|
| Cliente final por la web | "Mis datos" en la página del negocio | **Autoservicio e inmediato.** Pide un código por email, lo ingresa, y ve o borra sus datos. Ver o borrar exige un código de los últimos 10 minutos. También permite **rectificar** el nombre, el teléfono y el email (el email nuevo se confirma con un código que llega a esa dirección y se avisa a la anterior). **No es un acceso completo por sí solo**: muestra nombre, teléfono, email y la aceptación de la política, pero no los datos adicionales (`extra_data`), el historial de turnos, la lista de espera (la API la devuelve y la pantalla de "Mis datos" todavía no la muestra; los pedidos activos propios se ven y se dan de baja en la lista de espera de la página del negocio), las confirmaciones de asistencia, el registro de envíos ni las **notas internas** del negocio, que no se muestran al cliente en la web; para un pedido de acceso completo se sigue el procedimiento por email de abajo |
| Cliente final por Telegram | Comandos "mis datos" y "borrar mis datos" del bot | **Autoservicio e inmediato** |
| Cualquier persona, por email | `seguridad@agendemos.ar` | Se atiende manualmente según los pasos de abajo |
| Cliente de un negocio, por el negocio | El negocio | El negocio puede rectificar la ficha desde su panel; si pide supresión, el negocio usa la anonimización de la ficha |
| Staff u owner de un negocio | Su propio panel o email | Datos de la cuenta: se atiende por email; el cierre del negocio sigue el período de gracia y la purga |

## Procedimiento de un pedido por email

1. **Registrar** el pedido el mismo día: fecha y hora de recepción (de ahí corre el plazo), qué derecho, de qué persona,
   por qué canal. El registro lleva ids, no copias de los datos.
2. **Verificar la identidad** sin pedir más datos de los necesarios: responder al email del que sale el pedido con un
   código de verificación, o pedir que se haga por "Mis datos". No se entregan datos a quien no probó controlar el email
   o el canal de la ficha.
3. **Ubicar los datos.** Buscar la ficha por el email verificado, en todos los negocios donde haya una. Consultar
   [`mapa-datos.md`](mapa-datos.md) para no olvidar los sistemas externos.
4. **Atender según el derecho:**
   - **Acceso:** exportar lo que figura de la persona (fichas, canales, turnos, confirmaciones de asistencia, pedidos de lista de espera y avisos de hueco, registro de envíos manuales, aceptación de la política, los datos adicionales `extra_data`, que la web de "Mis datos" no muestra pero el bot sí, y las notas internas de su ficha) y enviarlo por el canal verificado. No se incluyen datos de otras personas: si una nota habla de terceros, esa parte se quita.
     - **Notas internas:** la persona no las ve en la web ni en el bot. Si pide acceso a sus datos, **el negocio se las entrega a mano**, dentro del plazo de 10 días corridos. Hoy ninguna pantalla del panel las muestra: Franco las consulta en la base, solo para leer y solo las de esa persona, se las pasa al negocio, y el negocio se las manda por el canal verificado o se las devuelve a Franco para la respuesta. La API del panel ya las devuelve (`GET /clientes/{id}`).
     - **Lo que no tiene pantalla:** ninguna pantalla del panel muestra todavía las notas, los pedidos de lista de espera, las confirmaciones de asistencia, los avisos de hueco ni el registro de envíos. La API del panel lista solo los pedidos de lista de espera activos de hoy en adelante, y no lista los avisos de hueco ni el registro de envíos. Para un pedido de acceso se consultan en la base, solo para leer y solo de esa persona.
   - **Rectificación o actualización:** el dato lo corrige **el negocio, desde su panel** (Clientes, la ficha; `PATCH /clientes/{id}`), no el administrador de plataforma: `platform_admin` no tiene privilegios sobre `end_customers` y `platform_admin_readonly` solo lee. Franco le pide el cambio al negocio y le avisa de qué dato corregir; si el negocio no responde dentro de los 5 días hábiles, Franco consulta al asesor legal antes de tocar la base a mano, igual que con la supresión.
   - **Supresión:** anonimizar la ficha con `anonymize_end_customer`. Esa función **no la puede ejecutar el
     administrador de plataforma** (se le revocó el permiso) y exige un actor autorizado en el contexto del negocio.
     Cómo se hace: (a) lo más simple, pedirle a la persona que use "Mis datos" en la página del negocio (o "borrar mis
     datos" en el bot), que es inmediato; (b) si no puede, **pedirle al negocio que anonimice la ficha desde su panel**
     (Clientes, la ficha, "Anonimizar", que exige escribir `ANONIMIZAR` y el permiso de eliminar clientes del owner o
     de quien lo tenga); (c) si el negocio no responde y el plazo de 5 días hábiles corre, Franco consulta al
     asesor legal antes de tocar la base a mano: no hay otro camino previsto en el producto. Cuando son varios
     negocios, se repite el pedido en cada uno. La anonimización borra el email, los canales, las sesiones y los
     códigos de la web, las notas internas de la ficha y el registro de envíos manuales, y cancela sus turnos pendientes futuros. **No desvincula el historial de turnos**: queda asociado a la ficha, que ya no tiene nombre, teléfono ni email. **Se conserva un seudónimo** (`channel_user_hash`, HMAC de su cuenta de Telegram) que permite reconocerla si vuelve y reactivar la ficha; no se borra salvo que la persona reactive la ficha o se purgue el negocio. Al titular se le dice con esas palabras (**texto a revisar por un abogado**: es seudonimización, no anonimización irreversible). También borra sus pedidos de lista de espera y avisos de hueco, los enlaces privados y las confirmaciones de sus turnos, y las respuestas guardadas del panel que la mencionan. Luego hay que borrar a mano lo de afuera:
       - Resend: buscar y borrar los emails enviados a esa dirección desde su panel o su API.
       - Sentry: buscar por la persona y borrar si algún evento la incluyera.
       - Google Calendar: el panel (y el bot, después del COMMIT) limpian los eventos al anonimizar; la web encola una sincronización que el enviador aplica. Verificar en el calendario del negocio que el evento quedó neutro; el Cron Job de purga solo reintenta los fallos.
       - Telegram: los mensajes del chat los controla la persona; no se pueden borrar desde el servidor.
       - WhatsApp: los mensajes mandados a mano quedan en el teléfono de quien los envió y en el de la persona. Se le pide al negocio que borre el chat de su lado; desde el servidor no se puede.
     Hoy no hay backups: el externo (30 días) y el de Supabase (7 días) son previstos y todavía no existen; cuando existan caducan por retención y no se editan. Si se restaura uno, se reaplica la anonimización
     (ver [`docs/restaurar-backup.md`](../restaurar-backup.md)).
5. **Responder** a la persona dentro del plazo, diciendo qué se hizo y qué quedó pendiente y por qué. Si el pedido se
   rechaza, la respuesta indica el motivo y que puede reclamar ante la AAIP.
6. **Cerrar el registro:** fecha de respuesta, qué se hizo y quién lo hizo. El plazo se cuenta desde el paso 1.

## Casos particulares

- **Pedido de una persona que no existe en el sistema:** se responde que no hay datos, sin revelar nada más.
- **Pedido de un tercero en nombre de la persona:** exige prueba de representación. A revisar por un abogado.
- **Datos que la ley manda conservar** (por ejemplo, obligaciones contables del negocio): se informa a la persona y se
  bloquea el uso en lugar de borrar. A revisar por un abogado.
- **Datos de salud u otros sensibles** cargados en un campo libre: se borran de inmediato y se avisa al negocio, porque
  no deben cargarse en el sistema.
- **Un pedido mal dirigido:** si la persona se dirige a Agendemos por datos que decide un negocio, se atiende igual y se
  avisa al negocio.

## Ensayo

Antes de abrir a clientes se hace un pedido de acceso y uno de supresión de punta a punta, con una cuenta propia, y se
cronometra. Los resultados se anotan en el registro de la sección anterior.
