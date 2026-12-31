import { CABECERA_PEDIDO_AUTOMATICO, solicitar } from "./cliente";
import { crearConClave } from "./idempotencia";
import type { Borrador, BorradoresDeHueco, EnvioConfirmado, Hueco, PedidoDeEnvio, ResumenDeHoy } from "./tiposDeHoy";

/** `automatico`: lo pide la pantalla sola, no la persona. */
export const leerHoy = (automatico = false) =>
  solicitar<ResumenDeHoy>("/hoy", automatico ? { cabeceras: { [CABECERA_PEDIDO_AUTOMATICO]: "1" } } : {});

/* Pedir un borrador no marca nada como enviado. Cada pedido emite un enlace nuevo: solo se pide al abrir la hoja. */

export const borradorDeRecordatorio = (bookingId: string) =>
  solicitar<Borrador>("/mensajes/borradores/recordatorio", { metodo: "POST", cuerpo: { booking_id: bookingId } });

export const borradorDeRecuperacion = (clienteId: string) =>
  solicitar<Borrador>("/mensajes/borradores/recuperacion", { metodo: "POST", cuerpo: { end_customer_id: clienteId } });

/** Un borrador por cada persona de la lista de espera a la que le sirve el hueco. */
export const borradoresDeHueco = ({ professional_id, start_at, end_at }: Hueco) =>
  solicitar<BorradoresDeHueco>("/mensajes/borradores/hueco", { metodo: "POST", cuerpo: { professional_id, start_at, end_at } });

/** El "sí, lo envié". Si no se sabe qué pasó, el reintento lleva la misma clave y no se registra dos veces. */
export const confirmarEnvio = (pedido: PedidoDeEnvio) => crearConClave<EnvioConfirmado>("/mensajes/envios", pedido);
