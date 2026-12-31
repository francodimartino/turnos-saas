import type { Turno } from "../../api/turnos";

type ConCliente = Pick<Turno, "customer_name" | "sin_cliente_identificable">;

export function nombreCompleto(t: ConCliente): string {
  return t.sin_cliente_identificable ? "sin cliente identificable" : (t.customer_name ?? "Sin nombre");
}

/** "Lucía P.": lo que entra en un bloque de la grilla. */
export function nombreBreve(t: ConCliente): string {
  if (t.sin_cliente_identificable || !t.customer_name) return nombreCompleto(t);
  const [nombre, ...resto] = t.customer_name.trim().split(/\s+/);
  const inicial = resto[0]?.charAt(0);
  return inicial ? `${nombre} ${inicial}.` : (nombre ?? t.customer_name);
}

/** El nombre de pila, para las preguntas y los avisos; `null` si no hay un cliente que nombrar. */
export function nombreDePila(t: ConCliente): string | null {
  if (t.sin_cliente_identificable || !t.customer_name) return null;
  return t.customer_name.trim().split(/\s+/)[0] ?? null;
}

/** Hay un pedido de cambio de horario sin resolver. */
export function pideCambio(t: Turno): boolean {
  return t.status === "confirmed" && t.starts_at_propuesto !== null && t.ends_at_propuesto !== null;
}

/** El pedido de turno nuevo ya pasó su vencimiento: el servidor no deja aprobarlo. */
export function pedidoVencido(t: Turno, ahora: number): boolean {
  return t.status === "pending" && t.pending_expires_at !== null && Date.parse(t.pending_expires_at) <= ahora;
}
