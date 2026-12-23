# Reset del TOTP de un owner

Un owner necesita `aal2` (segundo factor TOTP) para entrar al dashboard (ARCHITECTURE.md §3.6). Si perdió el autenticador no puede entrar solo. Franco puede borrarle el factor desde el admin; en su próximo login el owner vuelve a enrolar uno nuevo.

Resetear el TOTP **reabre una cuenta**: quien lo pida y lo logre se queda con el negocio. Por eso el reset se hace solo después de verificar quién es.

## Procedimiento

1. Llegó un pedido de reset (por el medio que sea). **No se hace nada todavía.**
2. Franco **llama por teléfono al número registrado en el alta del negocio**, el que figura en sus registros desde antes del pedido. **Nunca** a un número que da quien pide, ni uno nuevo que aparece en el mensaje, ni un mensaje de vuelta al mismo chat o email del pedido.
3. En la llamada confirma que habla con el owner (nombre del negocio, datos del alta que solo el dueño sabe). Si no puede confirmarlo, no hay reset.
4. Recién ahí, con su sesión de admin en `aal2`, ejecuta `POST /tenants/{id}/owner/reset-totp` con un `motivo` que deje constancia (por ejemplo, "perdió el celular; verificado por llamada al teléfono del alta el 12/03") y, si hace falta fijar a qué usuario se refiere, el `usuario_id` del owner.
5. Avisa al owner que en su próximo ingreso el dashboard le va a pedir configurar un autenticador nuevo.

## Qué queda registrado

Cada reset deja en `audit_log` (visible solo para el admin, nunca para el negocio) tres posibles filas según cómo termine: `owner_totp_reset_requested` (antes de borrar), y después `owner_totp_reset` con la cantidad de factores borrados, o `owner_totp_reset_failed` si la Auth Admin API falló. Cada una lleva el actor (el admin que lo hizo), el negocio, el usuario y el motivo. Nunca guarda ids de factor, claves ni códigos.

## Respuestas

- `200` con `factores_eliminados`: `0` significa que el owner ya no tenía factor (por ejemplo, un reset anterior); repetirlo es inocuo.
- `422 motivo_invalido`: falta el motivo, está vacío o pasa de 500 caracteres.
- `404 tenant_no_encontrado`.
- `409 usuario_no_es_owner`: el usuario no es el owner de ese negocio.
- `409 owner_sin_cuenta`: el owner todavía no aceptó la invitación, no hay nada que resetear.
- `502 auth_no_disponible`: falló la Auth Admin API; se puede reintentar.
- `403`: la sesión del admin no es `aal2`.
