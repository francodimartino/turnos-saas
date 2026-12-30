# Plantillas de aviso de incidente

> **A revisar por un abogado.** Estas plantillas son un punto de partida redactado por el equipo técnico. Antes de
> enviar cualquiera, las revisa un abogado: el contenido exacto, los plazos y a quién corresponde avisar dependen de la
> Ley 25.326 (y su decreto reglamentario 1558/2001), de las disposiciones de la Agencia de Acceso a la Información
> Pública (AAIP) vigentes a la fecha y de las circunstancias del incidente.

Quién envía: **Franco Di Martino**, responsable. Cuándo: ver el runbook, sección 3 de
[`runbook-incidentes.md`](runbook-incidentes.md). Se completan los corchetes. Nunca se incluyen datos de otras personas
ni detalles técnicos que faciliten repetir el ataque.

## Datos para completar antes de enviar

| Dato | Qué va |
|---|---|
| Fecha y hora en que se detectó | Con zona horaria |
| Fecha y hora estimada del inicio y del fin | Si se conocen; si no, "en estudio" |
| Qué pasó | Una o dos frases, en lenguaje claro |
| Qué datos de qué categoría de personas | Por ejemplo: nombre, teléfono y email de clientes de [negocio] |
| Cantidad aproximada de personas y de negocios | Un número o un rango |
| Riesgos para las personas | Por ejemplo: recibir mensajes fraudulentos |
| Qué se hizo para contener | Claves rotadas, acceso cerrado, etc. |
| Qué puede hacer la persona | Desconfiar de mensajes no pedidos, no compartir códigos |
| Contacto | `seguridad@agendemos.ar` |

## Plantilla 1: aviso a las personas afectadas

**Asunto:** Aviso importante sobre tus datos en Agendemos

Hola [nombre]:

Te escribimos para contarte que el [fecha] detectamos un incidente de seguridad que pudo afectar datos tuyos que
guardamos por tu relación con [nombre del negocio].

**Qué pasó.** [Descripción breve y sin tecnicismos.]

**Qué datos se vieron afectados.** [Lista: por ejemplo, tu nombre, tu teléfono y tu email.] No se vieron afectados
[contraseñas, medios de pago u otros datos que no estén incluidos, solo si es cierto].

**Qué hicimos.** [Medidas de contención y de corrección.]

**Qué te recomendamos.**
- Desconfiá de mensajes, llamadas o emails que no esperabas y que mencionen tus turnos.
- No compartas códigos de acceso con nadie: ni Agendemos ni el negocio te los van a pedir por WhatsApp, Telegram ni teléfono.
- [Otras medidas según el caso.]

**Tus derechos.** Podés pedir acceso, rectificación o supresión de tus datos escribiéndonos a
`seguridad@agendemos.ar`, o desde la sección "Mis datos" de la página de reservas del negocio. También podés presentar
una denuncia ante la Agencia de Acceso a la Información Pública (AAIP).

Lamentamos lo ocurrido. Si tenés dudas, respondé este email.

Franco Di Martino, Agendemos

## Plantilla 2: aviso a los negocios afectados

**Asunto:** Incidente de seguridad que afecta a [nombre del negocio]

Hola [nombre]:

El [fecha y hora] detectamos [descripción breve] que alcanzó datos de clientes de [nombre del negocio]: [categorías y
cantidad aproximada]. Ya [medidas de contención].

Vas a recibir [una novedad cada X horas / una vez resuelto] y, si corresponde, te vamos a pedir que informes a tus
clientes con el texto que preparamos (Plantilla 1). Podés escribirnos a `seguridad@agendemos.ar`.

## Plantilla 3: notificación a la AAIP

**A:** Agencia de Acceso a la Información Pública (AAIP). Dirección de contacto y canal: [a confirmar con el asesor legal].

**Asunto:** Notificación de incidente de seguridad que afecta datos personales

**1. Responsable de la base de datos.** [a completar: razón social o nombre y CUIT/CUIL de quien opera la plataforma], con domicilio en
[a completar: domicilio]. Contacto de seguridad: Franco Di Martino, `seguridad@agendemos.ar`. Inscripción en el Registro Nacional de
Bases de Datos: [a completar: número de inscripción, si existe].

**2. Fecha y hora de detección:** [dato]. **Fecha y hora estimada de inicio y fin del incidente:** [dato].

**3. Descripción del incidente.** [Qué pasó, cómo se detectó, causa conocida o en estudio.]

**4. Datos afectados.** Categorías: [identificación y contacto; historial de turnos; otros]. Cantidad aproximada de
titulares: [número]. Datos sensibles (art. 2 de la Ley 25.326): [sí / no / en estudio].

**5. Consecuencias probables para los titulares.** [Riesgo evaluado.]

**6. Medidas adoptadas.** De contención: [dato]. De corrección: [dato]. De prevención: [dato].

**7. Comunicación a los titulares.** [Enviada el (fecha) por (canal) / pendiente, prevista para (fecha)].

**8. Transferencias.** Los datos se alojan en Supabase (EE.UU. este, `us-east-1`) y los servicios corren en Render (EE.UU. este); los avisos
pasan por Resend y Telegram; el backup nocturno cifrado (previsto; borrar esta frase si todavía no existe), que incluirá los datos de acceso (esquema `auth`), se guardará en
Cloudflare R2 (previsto). [Indicar si el incidente involucra a alguno.]

**9. Información adicional.** Se enviará una ampliación cuando se complete la investigación.

Firma: Franco Di Martino. [Fecha]

## Registro de avisos

Cada aviso enviado se anota con fecha y hora, destinatario o grupo, texto enviado, cantidad de personas y medio. El
registro se conserva con el del incidente.
