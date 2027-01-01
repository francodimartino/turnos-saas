import { solicitar } from "./cliente";
import { crearConClave } from "./idempotencia";

import type { Esquemas } from "./tipos";

/** Fila del listado (sin `extra_data`) o detalle (con `extra_data`). */
export type ClienteListado = Esquemas["ClienteListadoOut"];
export type Cliente = Esquemas["ClienteOut"];
export type ListadoClientes = Esquemas["ListaClientesOut"];
export type ResultadoAnonimizar = Esquemas["AnonimizacionOut"];
export type ResultadoUnion = Esquemas["UnionClientesOut"];
export type UnionAnticipada = Esquemas["UnionAnticipadaOut"];
export type CanalCliente = Esquemas["CanalClienteOut"];
export type ClienteFicha = Esquemas["ClienteFichaOut"];
export type Pack = Esquemas["PackOut"];

export interface DatosCliente {
  phone: string;
  name: string;
  /** Alta: se omite si no se cargó. Edición: `null` lo borra. */
  email?: string | null;
  extra_data: Record<string, string>;
  /** Notas internas: `null` las borra. */
  notas?: string | null;
}

export const LIMITE_CLIENTES = 50;

export function listarClientes(busqueda: string, offset: number): Promise<ListadoClientes> {
  const consulta = new URLSearchParams({ limite: String(LIMITE_CLIENTES), offset: String(offset) });
  if (busqueda.trim() !== "") consulta.set("busqueda", busqueda.trim());
  return solicitar(`/clientes?${consulta.toString()}`);
}

export const detalleCliente = (id: string) => solicitar<ClienteFicha>(`/clientes/${encodeURIComponent(id)}`);
/** Tope de la API por pedido de packs. */
export const LIMITE_PACKS = 200;
export const listarPacksDe = async (id: string) =>
  (await solicitar<Esquemas["ListaPacksOut"]>(`/packs?end_customer_id=${encodeURIComponent(id)}&limite=${LIMITE_PACKS}`)).packs;
export const crearCliente = (d: DatosCliente) => crearConClave<Cliente>("/clientes", d);
export const modificarCliente = (id: string, d: Partial<DatosCliente>) =>
  solicitar<Cliente>(`/clientes/${encodeURIComponent(id)}`, { metodo: "PATCH", cuerpo: d });
/** `telefono`: el número que se vio en pantalla; si la ficha ya tiene otro, no se confirma nada. */
export const confirmarTelefono = (id: string, telefono: string) =>
  solicitar<Cliente>(`/clientes/${encodeURIComponent(id)}/telefono/confirmar`, { metodo: "POST", cuerpo: { telefono } });
/** `contrasenaActual`: la confirma quien no tiene segundo factor (con TOTP, el código se pide aparte). */
export const anonimizarCliente = (id: string, contrasenaActual?: string) =>
  solicitar<ResultadoAnonimizar>(`/clientes/${encodeURIComponent(id)}/anonimizar`, {
    metodo: "POST",
    ...(contrasenaActual === undefined ? {} : { cuerpo: { contrasena_actual: contrasenaActual } }),
  });
/** Con qué email quedaría la ficha `id` al unirle `absorberId`; no cambia nada. */
export const anticiparUnion = (id: string, absorberId: string) =>
  solicitar<UnionAnticipada>(`/clientes/${encodeURIComponent(id)}/unir?absorber_id=${encodeURIComponent(absorberId)}`);
/**
 * La ficha `id` queda; `absorberId` se mueve a ella y se anonimiza (irreversible). `emailMostrado`: el que se vio al
 * confirmar (`null`: ninguno); si quedaría otro, no se une nada.
 */
export const unirClientes = (id: string, absorberId: string, emailMostrado: string | null) =>
  solicitar<ResultadoUnion>(`/clientes/${encodeURIComponent(id)}/unir`, {
    metodo: "POST",
    cuerpo: { absorber_id: absorberId, email_mostrado: emailMostrado },
  });
