import { solicitar, solicitarSinContenido } from "./cliente";

import type { Esquemas } from "./tipos";

export type AgendaDelDia = Esquemas["AgendaOut"];
export type PedidoEnEspera = Esquemas["PedidoEnEsperaOut"];
export type TurnoDetalle = Esquemas["TurnoDetalleOut"];

/** Las ventanas y los espacios libres de cada profesional ese día. */
export const leerAgenda = (dia: string) => solicitar<AgendaDelDia>(`/agenda?dia=${encodeURIComponent(dia)}`);

/** Tope de la API por pedido. */
export const LIMITE_ESPERA = 200;

/** Los pedidos activos de hoy en adelante. */
export const listarEspera = async () =>
  (await solicitar<Esquemas["ListaEsperaOut"]>(`/lista-espera?limite=${LIMITE_ESPERA}`)).pedidos;

export const darDeBajaDeEspera = (id: string) =>
  solicitarSinContenido(`/lista-espera/${encodeURIComponent(id)}`, { metodo: "DELETE" });

/** El detalle trae lo que el listado no: las notas internas de la ficha. */
export const detalleTurno = (id: string) => solicitar<TurnoDetalle>(`/turnos/${encodeURIComponent(id)}`);
