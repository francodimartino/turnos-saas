import { fechaCalendario, fechaHora } from "../formato";
import { ETIQUETAS_ESTADO } from "./EstadoTenant";

/**
 * Nombres visibles de las acciones y entidades de `audit_log`. Un código que no esté acá se muestra tal cual;
 * `tests/test_auditoria_nombres_visibles.py` falla si el código del repo escribe uno sin nombre.
 */
export const ACCIONES: Readonly<Record<string, string>> = {
  account_totp_reset: "Código de verificación de una cuenta del equipo restablecido",
  anonymize_end_customer: "Anonimización de un cliente",
  auth_email_changed: "Cambio de email",
  auth_invitation_accepted: "Invitación aceptada",
  auth_logged_out: "Cierre de sesión",
  auth_negocio_seleccionado: "Entrada al negocio",
  auth_login_failed: "Ingreso fallido",
  auth_login_succeeded: "Ingreso",
  auth_mfa_enrolled: "Alta de la verificación en dos pasos",
  auth_mfa_failed: "Código de verificación incorrecto",
  auth_mfa_verified: "Verificación en dos pasos",
  auth_password_changed: "Cambio de contraseña",
  auth_password_recovered: "Contraseña recuperada por email",
  auth_session_refreshed: "Renovación de la sesión",
  availability_block_created: "Alta de bloqueo de agenda",
  availability_block_deleted: "Baja de bloqueo de agenda",
  availability_block_updated: "Cambio de bloqueo de agenda",
  availability_rule_created: "Alta de horario de atención",
  availability_rule_deleted: "Baja de horario de atención",
  availability_rule_updated: "Cambio de horario de atención",
  avisos_negocio_updated: "Cambio de avisos del negocio",
  booking_approved: "Turno aprobado",
  booking_cancelled: "Turno cancelado",
  booking_cancelled_by_customer: "Turno cancelado por el cliente",
  booking_change_approved: "Cambio de turno aprobado",
  booking_change_expired: "Cambio de turno vencido",
  booking_change_expired_discarded: "Cambio de turno vencido descartado",
  booking_change_rejected: "Cambio de turno rechazado",
  booking_completed: "Turno completado",
  booking_created: "Alta de turno",
  booking_expired: "Turno vencido",
  booking_move_requested: "Pedido de cambio de turno",
  booking_moved: "Turno movido",
  booking_moved_by_customer: "Turno movido por el cliente",
  booking_pack_granted: "Pack asignado",
  booking_pending_released_on_move: "Turno pendiente liberado al mover otro",
  booking_rejected: "Turno rechazado",
  bookings_cancelled_in_bulk: "Cancelación de varios turnos",
  calendar_scrub_discarded: "Limpieza de Calendar descartada",
  calendar_scrub_failed: "Limpieza de Calendar fallida",
  calendar_scrub_resolved: "Limpieza de Calendar resuelta",
  calendar_scrub_retry_failed: "Reintento de limpieza de Calendar fallido",
  calendar_sync_failed: "Sincronización con Calendar fallida",
  connect_google_calendar: "Conexión de Google Calendar",
  create_end_customer: "Alta de cliente por el bot",
  customer_created: "Alta de cliente",
  customer_updated: "Cambio de datos de un cliente",
  customers_merged: "Unión de fichas de clientes",
  disconnect_google_calendar: "Desconexión de Google Calendar",
  google_calendar_revocation_failed: "Revocación de Google Calendar fallida",
  impersonate_view: "Consulta de datos del negocio",
  link_customer_channel: "Vinculación de un canal del cliente",
  owner_totp_reset: "Código de verificación del dueño restablecido",
  owner_totp_reset_failed: "Restablecimiento del código del dueño fallido",
  owner_totp_reset_requested: "Pedido de restablecer el código del dueño",
  platform_settings_update: "Cambio de configuración de la plataforma",
  professional_created: "Alta de profesional",
  professional_deactivated: "Profesional desactivado",
  professional_deleted: "Baja de profesional",
  professional_service_assigned: "Servicio asignado a un profesional",
  professional_service_removed: "Servicio quitado a un profesional",
  professional_service_updated: "Cambio de servicio de un profesional",
  professional_updated: "Cambio de profesional",
  reactivate_end_customer: "Reactivación de un cliente",
  reaplicado: "Borrado reaplicado",
  service_created: "Alta de servicio",
  service_deleted: "Baja de servicio",
  service_updated: "Cambio de servicio",
  settings_updated: "Cambio de datos del local",
  staff_deactivated: "Persona del equipo desactivada",
  staff_invitation_accepted: "Invitación al equipo aceptada",
  staff_invited: "Invitación al equipo",
  staff_owner_granted: "Alta como dueño",
  staff_owner_revoked: "Quita del rol de dueño",
  staff_permissions_changed: "Cambio de permisos",
  staff_reactivated: "Persona del equipo reactivada",
  store_tenant_integration: "Carga de una integración",
  tenant_billing_update: "Cambio de facturación",
  tenant_create: "Alta de negocio",
  tenant_deactivate: "Baja de negocio",
  tenant_invite_failed: "Invitación al dueño fallida",
  tenant_invite_sent: "Invitación al dueño enviada",
  tenant_purge_step: "Paso de purga",
  tenant_reactivate: "Reactivación de negocio",
  tenant_slug_change: "Cambio de dirección web",
  tenant_suspend: "Suspensión de negocio",
  tenant_unsuspend: "Levantamiento de suspensión",
  update_end_customer_data: "Dato de cliente cargado por el bot",
  web_canal_email_verificado: "Email del cliente verificado",
  web_codigo_fallido: "Código por email incorrecto",
  web_codigo_pedido: "Código por email pedido",
  web_codigo_usado: "Código por email usado",
  web_codigos_vinculados: "Códigos vinculados a un cliente",
  web_ficha_completada: "Ficha de cliente completada",
  web_ficha_creada: "Ficha de cliente creada",
  web_hueco_tomado: "Hueco de la lista de espera tomado",
  web_lista_espera_anotada: "Anotado en la lista de espera",
  web_lista_espera_borrada: "Pedido de la lista de espera borrado",
  web_politica_aceptada: "Política de privacidad aceptada",
  web_sesion_cerrada: "Sesión de cliente cerrada",
  web_sesion_creada: "Sesión de cliente iniciada",
  web_sesion_reautenticada: "Sesión de cliente confirmada de nuevo",
  web_datos_editados: "Cliente cambió sus datos",
  web_email_cambiado: "Cliente cambió su email",
};

export const ENTIDADES: Readonly<Record<string, string>> = {
  auth: "Acceso",
  availability_blocks: "Bloqueo de agenda",
  availability_rules: "Horario de atención",
  avisos_negocio_config: "Avisos del negocio",
  booking_packs: "Pack",
  bookings: "Turno",
  canales_cliente: "Canal del cliente",
  codigos_web: "Código por email",
  end_customers: "Cliente",
  lista_espera: "Lista de espera",
  platform_settings: "Configuración de la plataforma",
  professional_services: "Servicio de un profesional",
  professionals: "Profesional",
  services: "Servicio",
  sesiones_web: "Sesión de cliente",
  tenant_integrations: "Integración",
  tenant_user: "Persona del equipo",
  tenant_users: "Persona del equipo",
  tenants: "Negocio",
};

type Nombres = Readonly<Record<string, string>>;

/** Claves de `metadata`. `tests/test_auditoria_nombres_visibles.py` controla las que escribe el SQL y la purga. */
export const CLAVES: Nombres = {
  a: "a",
  absorbida_id: "ficha absorbida",
  agregados: "permisos agregados",
  anterior: "antes",
  attempt: "intento",
  avisos: "avisos",
  avisos_fallidos: "avisos fallidos",
  avisos_negocio_config_deleted: "configuraciones de avisos borradas",
  booking_id: "turno",
  bookings_cancelled: "turnos cancelados",
  cambios: "cambios",
  campo: "dato",
  campos: "datos modificados",
  canal: "canal",
  canal_email: "avisar por email",
  canales: "canales",
  canceladas: "cancelados",
  cantidad: "cantidad",
  claves: "datos modificados",
  codigo: "motivo",
  codigos_web_deleted: "códigos por email borrados",
  confirmation_mode: "confirmación",
  count: "cantidad",
  day_of_week: "día",
  de: "de",
  desde: "antes",
  email_descartado: "email descartado",
  estado: "estado",
  event_id: "evento",
  factores_eliminados: "factores borrados",
  failed: "fallidos",
  fields_anonymized: "datos anonimizados",
  hasta: "ahora",
  inicio: "inicio",
  inicio_nuevo: "inicio nuevo",
  inicio_propuesto: "inicio propuesto",
  integration_id: "integración",
  integration_type: "integración",
  intentos: "intentos",
  key: "ajuste",
  logo_pendiente_de_borrar: "logo pendiente de borrar",
  motivo: "motivo",
  nuevo: "ahora",
  omitidas: "omitidos",
  omitidos: "omitidos",
  origen: "origen",
  outbox_deleted: "avisos en cola borrados",
  packs: "packs",
  paid_until: "pagado hasta",
  paso: "paso",
  pending_invite_emails_cleared: "emails de invitación borrados",
  permission_keys: "permisos",
  por_defecto: "configuración por defecto",
  precio: "precio",
  professional_id: "profesional",
  professionals_anonymized: "profesionales anonimizados",
  quitados: "permisos quitados",
  recibe_avisos: "recibe avisos",
  reduccion_confirmada: "reducción confirmada",
  registros_envio: "registros de envío",
  restantes: "restantes",
  service_id: "servicio",
  sesiones_cerradas: "sesiones cerradas",
  sesiones_web_deleted: "sesiones de clientes borradas",
  siguiente_paso: "siguiente paso",
  slug: "dirección web",
  slug_anterior: "dirección web anterior",
  slug_nuevo: "dirección web nueva",
  slugs_anteriores_deleted: "direcciones web anteriores borradas",
  staff_id: "persona",
  start_at_anterior: "inicio anterior",
  start_at_nuevo: "inicio nuevo",
  step: "paso",
  telefono_descartado: "teléfono descartado",
  total_sessions: "sesiones",
  turnos: "turnos",
  usuario_id: "usuario",
  franja: "franja horaria",
  turno_id: "turno",
  version: "versión",
  vinculo: "cuenta vinculada",
  vista: "vista",
};

/** Pasos de la purga (SQL y `platform_admin/purga.py`). */
export const PASOS_PURGA: Nombres = {
  begin_tenant_purge: "inicio de la purga",
  calendar_scrub: "limpieza de Calendar",
  anonymize_end_customers: "anonimización de clientes",
  delete_bot_sessions: "borrado de conversaciones del bot",
  delete_vault_secrets: "borrado de credenciales",
  collect_auth_users: "relevamiento de cuentas de acceso",
  delete_auth_accounts: "borrado de cuentas de acceso",
  delete_logo: "borrado del logo",
  mark_tenant_purged: "negocio marcado como purgado",
};

/** Nombres de datos: columnas y ajustes del local que llegan en `campos`, `claves` o `fields_anonymized`. */
const DATOS: Nombres = {
  billing_notes: "notas de facturación",
  booking_approval_timeout_hours: "plazo para aprobar turnos",
  booking_max_active_per_customer: "máximo de turnos activos por cliente",
  booking_max_advance_days: "anticipación máxima",
  booking_max_per_hour: "máximo de reservas por hora",
  booking_min_notice_minutes: "anticipación mínima",
  canales_cliente: "canales del cliente",
  cancelacion_plazo_horas: "plazo de cancelación",
  channel_user_id: "identificador del canal",
  codigos_web: "códigos por email",
  color_principal: "color principal",
  color_secundario: "color secundario",
  deposit_amount: "seña",
  duration_minutes: "duración",
  email: "email",
  end_at: "fin",
  end_customer_extra_fields: "datos adicionales de clientes",
  end_time: "hora de fin",
  extra_data: "datos adicionales",
  is_active: "activo",
  local_contacto: "contacto del local",
  local_direccion: "domicilio del local",
  local_horarios: "horarios del local",
  logo_ruta: "logo",
  name: "nombre",
  nombre: "nombre",
  notification_outbox: "avisos en cola",
  "notifications_log.last_error": "errores de envío",
  paid_until: "pagado hasta",
  "payments.payer": "datos del pagador",
  phone: "teléfono",
  politica_aceptada_at: "fecha de aceptación de la política",
  politica_version: "versión de la política",
  price: "precio",
  reason: "motivo",
  sesiones_web: "sesiones",
  start_at: "inicio",
  start_time: "hora de inicio",
  telefono: "teléfono",
  tenant_user_id: "cuenta vinculada",
  day_of_week: "día",
};

const PERMISOS: Nombres = {
  approve_bookings: "aprobar turnos",
  delete_customers: "borrar clientes",
  edit_prices: "editar precios",
  manage_customers: "gestionar clientes",
  manage_schedule: "gestionar la agenda",
  manage_staff: "gestionar el equipo",
  view_bookings: "ver turnos",
  view_reports: "ver reportes",
};

const ESTADOS_TURNO: Nombres = {
  pending: "pendiente",
  confirmed: "confirmado",
  cancelled: "cancelado",
  completed: "completado",
};

const CANALES: Nombres = {
  bot: "bot",
  dashboard: "panel del negocio",
  email: "email",
  staff: "panel del negocio",
  telegram: "Telegram",
  web: "web",
  whatsapp: "WhatsApp",
};

/** Motivos que el código escribe como clave; un motivo escrito por una persona se muestra tal cual. */
const MOTIVOS: Nombres = {
  calendar_no_configurado: "Calendar sin configurar",
  calendario_no_configurado: "Calendar sin configurar",
  cambio_horario_expirado: "venció el pedido de cambio de horario",
  cambio_horario_expirado_original_pasado: "venció el pedido de cambio y el horario original ya pasó",
  codigo_mfa_invalido: "código de verificación incorrecto",
  conexion_eliminada: "conexión eliminada",
  configuracion_calendar: "configuración de Calendar",
  credenciales_invalidas: "email o contraseña incorrectos",
  error_api: "error del servicio de Google",
  error_base: "error de la base de datos",
  error_inesperado: "error inesperado",
  error_red: "error de red",
  evento_sin_guardar: "evento sin guardar",
  pending_expirado: "venció el plazo para aprobar",
  plazo_calendario: "Calendar tardó demasiado",
  sin_config_google: "Google sin configurar",
  sin_integracion: "sin integración",
  sin_permiso: "sin permiso",
  timeout: "tiempo de espera agotado",
  token_vencido: "la conexión venció",
  auth_no_disponible: "autenticación no disponible",
  demasiados_intentos: "demasiados intentos",
  ErrorInvitacion: "falló el envío de la invitación",
  sin_acceso_admin: "la cuenta no es administradora",
  solicitud_rechazada: "solicitud rechazada",
  turno_cambiante: "el turno cambió mientras se procesaba",
};

/** Valores que son códigos, según la clave. Lo que no figure (ids, textos, números) se muestra tal cual. */
const VALORES: Readonly<Record<string, Nombres>> = {
  a: ESTADOS_TURNO,
  campo: DATOS,
  campos: DATOS,
  canal: CANALES,
  claves: DATOS,
  codigo: MOTIVOS,
  confirmation_mode: { auto: "automática", approval: "con aprobación", deposit: "con seña" },
  de: ESTADOS_TURNO,
  desde: ETIQUETAS_ESTADO,
  estado: ESTADOS_TURNO,
  fields_anonymized: DATOS,
  hasta: ETIQUETAS_ESTADO,
  integration_type: {
    google_calendar: "Google Calendar",
    mercadopago: "Mercado Pago",
    telegram_bot: "bot de Telegram",
    whatsapp_business: "WhatsApp Business",
  },
  key: { tenant_deletion_grace_period_days: "período de gracia de la baja (días)" },
  motivo: MOTIVOS,
  origen: { bloque: "cancelación en bloque" },
  paso: { factores: "borrado del código", sesiones: "cierre de sesiones", sesiones_final: "cierre final de sesiones" },
  permission_keys: PERMISOS,
  agregados: PERMISOS,
  quitados: PERMISOS,
  siguiente_paso: {
    enrolar_mfa: "configurar la verificación en dos pasos",
    listo: "ninguno",
    verificar_mfa: "pedir el código de verificación",
  },
  step: PASOS_PURGA,
  vista: {
    booking: "un turno",
    bookings: "turnos",
    clientes: "clientes",
    packs: "packs",
    profesionales: "profesionales",
    servicios: "servicios",
  },
};

const FECHAS = new Set(["inicio", "inicio_nuevo", "inicio_propuesto", "start_at_anterior", "start_at_nuevo"]);

function esObjeto(v: unknown): v is Readonly<Record<string, unknown>> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** `clave` es la del par de primer nivel: dentro de `{anterior, nuevo}` manda la de afuera. */
function textoValor(clave: string, valor: unknown): string {
  if (valor === null || valor === undefined) return "sin valor";
  if (typeof valor === "boolean") return valor ? "sí" : "no";
  if (Array.isArray(valor)) {
    if (valor.length === 0) return "ninguno";
    return valor.map((v) => textoValor(clave, v)).join(", ");
  }
  if (esObjeto(valor)) return `(${textoPares(valor, clave)})`;
  if (typeof valor !== "string") return String(valor);
  if (FECHAS.has(clave)) return fechaHora(valor);
  if (clave === "paid_until") return fechaCalendario(valor);
  const http = clave === "motivo" ? /^http_(\d+)$/.exec(valor) : null;
  if (http) return `error del servicio de Google (HTTP ${http[1]})`;
  return VALORES[clave]?.[valor] ?? valor;
}

function textoPares(objeto: Readonly<Record<string, unknown>>, claveDeAfuera?: string): string {
  return Object.entries(objeto)
    .map(([clave, valor]) => {
      const propia = (clave === "anterior" || clave === "nuevo") && claveDeAfuera ? claveDeAfuera : clave;
      return `${CLAVES[clave] ?? clave}: ${textoValor(propia, valor)}`;
    })
    .join("; ");
}

/** El `metadata` de una fila como "etiqueta: valor", en español. */
export function textoDetalle(metadata: Readonly<Record<string, unknown>>): string {
  return textoPares(metadata) || "—";
}
