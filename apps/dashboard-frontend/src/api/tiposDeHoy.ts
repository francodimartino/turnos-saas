/* Los nombres que usa el panel para las formas de `GET /hoy` y de `/mensajes`, sacadas del contrato generado. */
import type { Esquemas } from "./tipos";

export type ResumenDeHoy = Esquemas["HoyOut"];
export type TareaDeHoy = ResumenDeHoy["tareas"][number];
export type TramoDeOnda = Esquemas["MediaHoraOut"];
export type Hueco = Esquemas["HuecoDeHoyOut"];
export type TurnoSinConfirmar = Esquemas["TurnoSinConfirmarOut"];
export type ClienteParaRecuperar = Esquemas["ClienteParaRecuperarOut"];

export type Borrador = Esquemas["BorradorOut"];
export type BorradoresDeHueco = Esquemas["BorradoresDeHuecoOut"];
export type PedidoDeEnvio = Esquemas["EnvioCuerpo"];
export type EnvioConfirmado = Esquemas["EnvioOut"];
