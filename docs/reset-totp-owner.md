# Reset del TOTP de un owner

Un owner necesita `aal2` (segundo factor TOTP) para entrar al dashboard (ARCHITECTURE.md §3.6). Si perdió el autenticador no puede entrar solo. Franco puede borrarle el factor desde el admin; en su próximo login el owner vuelve a enrolar uno nuevo. El reset también **cierra todas las sesiones abiertas de ese owner**: el autenticador perdido puede estar en manos de otra persona y una sesión que ya estaba abierta no necesita el segundo factor para seguir.

Resetear el TOTP **reabre una cuenta**: quien lo pida y lo logre se queda con el negocio. Por eso el reset se hace solo después de verificar quién es.

## Procedimiento

1. Llegó un pedido de reset (por el medio que sea). **No se hace nada todavía.**
2. Franco **llama por teléfono al número registrado en el alta del negocio**, el que figura en sus registros desde antes del pedido. **Nunca** a un número que da quien pide, ni uno nuevo que aparece en el mensaje, ni un mensaje de vuelta al mismo chat o email del pedido.
3. En la llamada confirma que habla con el owner (nombre del negocio, datos del alta que solo el dueño sabe). Si no puede confirmarlo, no hay reset.
4. Recién ahí, con su sesión de admin en `aal2`, lo ejecuta desde la ficha del negocio: la tarjeta "Acceso del dueño", en "Segundo factor", lista los owners (`GET /tenants/{id}/owners`) y cada uno con cuenta tiene su botón `Reiniciar segundo factor`, que pide el motivo, muestra a quién se resetea, avisa de que vale para la cuenta entera (al terminar dice en cuántos negocios más está, sin nombrarlos) y, si hace falta, un código TOTP reciente del admin (403 `reautenticacion_requerida`). Detrás está `POST /tenants/{id}/owner/reset-totp` con un `motivo` que deje constancia (por ejemplo, "perdió el celular; verificado por llamada al teléfono del alta el 12/03") y, si hace falta fijar a qué usuario se refiere, el `usuario_id` del owner.
5. Avisa al owner que en su próximo ingreso el dashboard le va a pedir configurar un autenticador nuevo, y que las sesiones que tenía abiertas (celular, otras computadoras) se cerraron: tiene que volver a iniciar sesión.

## Qué se cierra

- Solo las sesiones de la cuenta del owner indicado (con sus refresh tokens): las de otras cuentas, del mismo negocio o de otros, siguen como estaban.
- El factor y las sesiones son de la **cuenta**, no del negocio: si esa persona está en más de un negocio, el reset vale en todos. La respuesta dice cuántas otras pertenencias aceptadas de negocios no purgados tiene (`otros_negocios`, solo la cantidad).
- El owner ya no puede renovar su sesión: el refresh con el token viejo devuelve `401`. Un access token ya emitido sigue valiendo hasta su vencimiento propio (minutos), pero no se puede renovar.
- Orden: se cierran las sesiones, se borran los factores y se vuelven a cerrar las sesiones (el segundo cierre elimina la ventana en la que un login con el factor viejo, completado entre el primer cierre y el borrado, habría sobrevivido). Si falla el primer cierre, el factor no se toca; si falla el borrado, las sesiones ya están cerradas; si falla el segundo cierre, el factor ya está borrado y se repite el cierre. En todos los casos queda `owner_totp_reset_failed` y se reintenta con el mismo pedido (es idempotente). Cualquier error de la Auth Admin API (red, timeout, respuesta inesperada) responde 502 `auth_no_disponible`, nunca 500.

## Qué queda registrado

Cada reset deja en `audit_log` (visible solo para el admin, nunca para el negocio) tres posibles filas según cómo termine: `owner_totp_reset_requested` (antes de borrar), y después `owner_totp_reset` con la cantidad de factores borrados y de sesiones cerradas (`sesiones_cerradas`, solo el número, sin tokens), o `owner_totp_reset_failed` si falló el cierre de sesiones o la Auth Admin API (con `paso`: `sesiones` el primer cierre, `factores` el borrado o `sesiones_final` el cierre final). Cada una lleva el actor (el admin que lo hizo), el negocio, el usuario y el motivo. Nunca guarda ids de factor, claves ni códigos.

Cada uno de los otros negocios de la cuenta con pertenencias aceptadas de negocios no purgados (también desactivadas, o de negocios suspendidos o dados de baja) recibe además una fila `account_totp_reset` con el actor, su propio usuario y los factores borrados: sin motivo, sin sesiones y sin nombrar a ningún otro negocio.

## Respuestas

- `200` con `factores_eliminados` y `sesiones_cerradas`: `0` significa que el owner ya no tenía factor o sesiones (por ejemplo, un reset anterior); repetirlo es inocuo.
- `422 motivo_invalido`: falta el motivo, está vacío o pasa de 500 caracteres.
- `404 tenant_no_encontrado`.
- `409 usuario_no_es_owner`: el usuario no es el owner de ese negocio.
- `409 owner_sin_cuenta`: el owner todavía no aceptó la invitación, no hay nada que resetear.
- `502 auth_no_disponible`: falló la Auth Admin API; el resultado puede ser parcial (sesiones ya cerradas, parte de los factores borrados); reintentar hasta que responda 200.
- `502 sesiones_no_cerradas`: falló el primer cierre de sesiones en la base; el factor no se tocó; se puede reintentar.
- `502 sesiones_no_cerradas_tras_borrar`: el factor ya se borró pero falló el cierre final de sesiones; el reseteo quedó a medias y reintentarlo lo completa.
- `403 reautenticacion_requerida`: hace falta un código TOTP reciente del admin; el panel abre el diálogo y repite el pedido una vez.
- `403`: la sesión del admin no es `aal2`.
