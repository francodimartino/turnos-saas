/** Precio y duración como se leen en la calle: "$ 8.500", "1 h 30 min". */

const PESOS = new Intl.NumberFormat("es-AR", { style: "currency", currency: "ARS", maximumFractionDigits: 0 });
const PESOS_CON_CENTAVOS = new Intl.NumberFormat("es-AR", { style: "currency", currency: "ARS", minimumFractionDigits: 2 });

export const PRECIO_A_CONSULTAR = "Consultar";

/** "Consultar" si el precio falta o no es un número positivo: no se muestra un "$ 0" que parece un error. */
export function formatearPrecio(precio: number | null | undefined): string {
  if (typeof precio !== "number" || !Number.isFinite(precio) || precio <= 0) return PRECIO_A_CONSULTAR;
  return (Number.isInteger(precio) ? PESOS : PESOS_CON_CENTAVOS).format(precio).replace(/\s/g, " ");
}

export function formatearDuracion(minutos: number): string {
  const m = Math.max(0, Math.round(minutos));
  if (m < 60) return `${m} min`;
  const horas = Math.floor(m / 60);
  const resto = m % 60;
  return resto === 0 ? `${horas} h` : `${horas} h ${resto} min`;
}
