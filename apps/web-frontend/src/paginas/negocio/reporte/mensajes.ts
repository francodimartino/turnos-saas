import { ErrorApi } from "../../../api/cliente";
import { conEspera, deRed, GENERICO } from "../../../compartido/mensajesDeError";

/** Qué mostrar cuando `POST /negocios/{slug}/reportes` falla: 400 captcha, 422, 429 con espera, 503 y red. */
export function mensajeAlDenunciar(e: unknown): string {
  const red = deRed(e);
  if (red !== null) return `No pudimos enviar el reporte. ${red}`;
  if (e instanceof ErrorApi) {
    if (e.estado === 400 || e.codigo === "turnstile_invalido") return "No pudimos verificar que sos una persona. Completá la verificación de nuevo y volvé a enviar.";
    if (e.codigo === "demasiados_pedidos" || e.estado === 429) return conEspera("Enviaste demasiados reportes.", e);
    if (e.codigo === "turnstile_no_disponible") return conEspera("La verificación anti-bots no está disponible en este momento.", e);
    if (e.codigo === "envio_no_disponible") return conEspera("No pudimos registrar el reporte en este momento.", e);
    if (e.estado === 503) return conEspera("El servicio no está disponible en este momento.", e);
    if (e.estado === 422) return "El reporte tiene datos que no podemos aceptar. Revisá el motivo y el detalle.";
    if (e.codigo === "origen_no_permitido") return "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo.";
  }
  return GENERICO;
}
