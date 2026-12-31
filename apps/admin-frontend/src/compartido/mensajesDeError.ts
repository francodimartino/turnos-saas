import { ErrorApi } from "../api/cliente";
import { MENSAJES_DE_CONTRASENA } from "./contrasena/useCambioContrasena";

/**
 * Mensajes propios del panel, por código de error del backend. El texto que manda el servidor nunca se muestra: usa
 * nombres internos ("tenant", "owner_email"…) que la persona no conoce. Un código sin mensaje usa el de la pantalla.
 */
const MENSAJES: Readonly<Record<string, string>> = {
  ...MENSAJES_DE_CONTRASENA,
  contrasena_debil:
    "La contraseña nueva no sirve: usá al menos 12 caracteres, mejor una frase larga, y evitá las contraseñas comunes, las repetidas, las secuencias como 123456789012 y las que contienen tu email o el nombre del producto.",
  sin_conexion: "No se pudo conectar con el servidor",
  no_autenticado: "La sesión venció o no es válida. Volvé a ingresar.",
  sesion_vencida: "La sesión venció. Volvé a ingresar.",
  sin_acceso_admin: "Esta cuenta no es administradora de la plataforma.",
  credenciales_invalidas: "El email o la contraseña no coinciden.",
  codigo_mfa_invalido: "Ese código no es. Probá con el nuevo.",
  mfa_ya_configurada: "La verificación en dos pasos ya está configurada en esta cuenta.",
  auth_no_disponible: "El servicio de autenticación no está disponible. Probá de nuevo en unos minutos.",
  demasiados_intentos: "Demasiados intentos. Esperá un rato antes de volver a probar.",
  reautenticacion_requerida: "Hace falta volver a confirmar tu identidad para hacer esta acción.",
  origen_no_permitido: "Acceso no permitido.",
  solicitud_rechazada: "No se pudo completar la operación. Revisá los datos y probá de nuevo.",
  tenant_no_encontrado: "El negocio no existe.",
  booking_no_encontrado: "El turno no existe.",
  limpieza_no_pendiente: "Esa limpieza no existe o ya no está pendiente.",
  purga_en_curso: "La purga de este negocio está en curso: no admite cambios.",
  transicion_invalida: "La acción no se puede hacer en el estado actual del negocio.",
  slug_en_uso: "Ya hay un negocio con esa dirección web.",
  slug_invalido: "La dirección web no es válida: usá solo minúsculas, números y guiones, entre 3 y 40 caracteres.",
  slug_reservado: "Esa dirección web está reservada por la plataforma: elegí otra.",
  motivo_invalido: "El motivo no es válido: tiene que tener entre 1 y 500 caracteres.",
  bot_ya_conectado: "Ese bot ya está conectado a otro negocio.",
};

/** Campos que puede nombrar un error de validación del backend (en ese orden: `name` es el más genérico). */
const CAMPOS_INVALIDOS: readonly (readonly [RegExp, string])[] = [
  [/owner_email/, "Revisá el email del dueño: no es un email válido."],
  [/owner_nombre/, "Revisá el nombre del dueño: es obligatorio, de hasta 120 caracteres y sin caracteres especiales."],
  [/billing_notes/, "Revisá las notas de facturación: son demasiado largas o tienen caracteres no permitidos."],
  [/paid_until/, "Revisá la fecha de «Pagado hasta»."],
  [/bot_token|webhook|secret/, "Revisá el token del bot y el secreto del webhook: no tienen el formato esperado."],
  [/\bname\b/, "Revisá el nombre del negocio: es obligatorio y sin caracteres especiales."],
];

const DATOS_INVALIDOS = "Revisá los datos ingresados.";

/** El nombre del campo sale del texto del servidor; lo que se muestra es siempre un mensaje propio. */
function mensajeDeValidacion(textoDelServidor: string): string {
  return CAMPOS_INVALIDOS.find(([campo]) => campo.test(textoDelServidor))?.[1] ?? DATOS_INVALIDOS;
}

export function mensajeDeError(e: unknown, porDefecto = "No se pudo completar la operación"): string {
  if (!(e instanceof ErrorApi)) return porDefecto;
  if (e.codigo === "datos_invalidos" || e.codigo === "parametros_invalidos") return mensajeDeValidacion(e.message);
  return MENSAJES[e.codigo] ?? porDefecto;
}
