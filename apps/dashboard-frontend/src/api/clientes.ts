import { solicitar } from "./cliente";
import { crearConClave } from "./idempotencia";

import type { Esquemas } from "./tipos";

/** Fila del listado (sin `extra_data`) o detalle (con `extra_data`). */
export type ClienteListado = Esquemas["ClienteListadoOut"];
export type Cliente = Esquemas["ClienteOut"];
export type ListadoClientes = Esquemas["ListaClientesOut"];
export type ResultadoAnonimizar = Esquemas["AnonimizacionOut"];
export type ResultadoUnion = Esquemas["UnionClientesOut"];
export type CanalCliente = Esquemas["CanalClienteOut"];

export interface DatosCliente {
  phone: string;
  name: string;
  /** Alta: se omite si no se cargó. Edición: `null` lo borra. */
  email?: string | null;
  extra_data: Record<string, string>;
}

export const LIMITE_CLIENTES = 50;

export function listarClientes(busqueda: string, offset: number): Promise<ListadoClientes> {
  const consulta = new URLSearchParams({ limite: String(LIMITE_CLIENTES), offset: String(offset) });
  if (busqueda.trim() !== "") consulta.set("busqueda", busqueda.trim());
  return solicitar(`/clientes?${consulta.toString()}`);
}

export const detalleCliente = (id: string) => solicitar<Cliente>(`/clientes/${encodeURIComponent(id)}`);
export const crearCliente = (d: DatosCliente) => crearConClave<Cliente>("/clientes", d);
export const modificarCliente = (id: string, d: Partial<DatosCliente>) =>
  solicitar<Cliente>(`/clientes/${encodeURIComponent(id)}`, { metodo: "PATCH", cuerpo: d });
/** `contrasenaActual`: la confirma quien no tiene segundo factor (con TOTP, el código se pide aparte). */
export const anonimizarCliente = (id: string, contrasenaActual?: string) =>
  solicitar<ResultadoAnonimizar>(`/clientes/${encodeURIComponent(id)}/anonimizar`, {
    metodo: "POST",
    ...(contrasenaActual === undefined ? {} : { cuerpo: { contrasena_actual: contrasenaActual } }),
  });
/** La ficha `id` queda; `absorberId` se mueve a ella y se anonimiza (irreversible). */
export const unirClientes = (id: string, absorberId: string) =>
  solicitar<ResultadoUnion>(`/clientes/${encodeURIComponent(id)}/unir`, {
    metodo: "POST",
    cuerpo: { absorber_id: absorberId },
  });
