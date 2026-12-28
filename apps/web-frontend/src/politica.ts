/**
 * Versión de la política de privacidad vigente. Es el único lugar donde se escribe y la muestra la página de privacidad.
 * El web-backend la compara con la suya (`web_backend/politica.py`, `VERSION_POLITICA`) al reservar: con otra versión
 * responde 409 `politica_desactualizada`, y al aceptar guarda `politica_version` en la ficha (ARCHITECTURE.md §2.12).
 * Al cambiar el texto de la política se cambia en los dos lugares; un test de pytest los compara. Quien aceptó una
 * versión anterior vuelve a aceptar la nueva en su próxima reserva.
 */
export const VERSION_POLITICA = "2026-12-28";

/**
 * Plazos que la política le promete a la persona. Cada uno repite una constante del web-backend (`web_backend/acceso.py`
 * y `web_backend/consultas_acceso.py`) y un test de pytest los compara: si el servicio cambia un plazo, la política
 * tiene que cambiar con él.
 */
export const PLAZOS = {
  /** Cuánto vale un código de acceso enviado por email. */
  codigoVigenciaMinutos: 10,
  /** Cuánto se conservan los códigos y los registros que cuentan los topes por hora (códigos pedidos, intentos fallidos, reservas por IP). */
  topesConservacionMinutos: 60,
  /** Cuánto dura una sesión en un dispositivo, desde que se creó, aunque se use todos los días. */
  sesionDias: 30,
  /** Cuánto puede pasar sin usar la sesión antes de que venza. */
  sesionInactividadDias: 14,
  /** Hace cuánto como máximo tiene que haberse verificado un código para ver o borrar los propios datos. */
  verificacionRecienteMinutos: 10,
} as const;

/** Servicios de terceros que tocan datos personales y qué hace cada uno. Un test exige que la política nombre a todos. */
export const PROVEEDORES = [
  { nombre: "Supabase", para: "guarda la base de datos del sistema, en servidores de Estados Unidos (región este): tus datos personales salen de Argentina hacia ese país" },
  { nombre: "Render", para: "ejecuta los servicios que procesan reservas, avisos y borrados" },
  { nombre: "Vercel", para: "entrega esta página web" },
  { nombre: "Cloudflare", para: "protege y filtra el tráfico hacia los servicios y gestiona el dominio" },
  { nombre: "Turnstile", para: "el control anti-robots de Cloudflare que se resuelve antes de pedir un código" },
  { nombre: "Resend", para: "envía por email los códigos de acceso y los avisos" },
  { nombre: "Telegram", para: "entrega los avisos si la persona usa el bot de Telegram del negocio" },
  { nombre: "Google Calendar", para: "refleja los turnos en la agenda del profesional, si el negocio la conectó" },
  { nombre: "Sentry", para: "recibe reportes técnicos de errores, configurados para no incluir datos personales" },
] as const;
