import { isoALocal } from "../../compartido/formato";

/** Las fechas de un bloqueo como se leen en la lista, siempre en la zona del negocio. */

function partes(iso: string) {
  const local = isoALocal(iso);
  return { dia: local.slice(0, 10), hora: local.slice(11, 16) };
}

// Los días son textos AAAA-MM-DD del calendario del negocio: la cuenta se hace en UTC para no depender del equipo.
const enUtc = (dia: string) => new Date(`${dia}T00:00:00Z`);
const formato = (dia: string, opciones: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("es-AR", { ...opciones, timeZone: "UTC" }).format(enUtc(dia));

/** "de enero", con el año solo si la fecha está a un año o más (si no, no hay de qué confundirse). */
function mes(dia: string, hoy: string): string {
  const lejos = enUtc(dia).getTime() - enUtc(hoy).getTime() >= 365 * 86_400_000;
  return `de ${formato(dia, { month: "long" })}${lejos ? ` de ${dia.slice(0, 4)}` : ""}`;
}

const numero = (dia: string) => String(Number(dia.slice(8, 10)));

/** "Vie 1 de enero" */
function diaEntero(dia: string, hoy: string): string {
  const semana = formato(dia, { weekday: "short" }).replace(".", "");
  return `${semana.charAt(0).toUpperCase()}${semana.slice(1)} ${numero(dia)} ${mes(dia, hoy)}`;
}

/**
 * "Vie 1 de enero", "11 al 24 de enero" o, si no son días completos, con las horas. El fin no entra en el bloqueo: uno
 * que termina a las 00:00 llega hasta el día anterior.
 */
export function cuandoDelBloqueo(inicio: string, fin: string, ahora: Date = new Date()): string {
  const desde = partes(inicio);
  const hasta = partes(fin);
  const hoy = partes(ahora.toISOString()).dia;
  if (desde.hora === "00:00" && hasta.hora === "00:00") {
    const ultimo = partes(new Date(new Date(fin).getTime() - 86_400_000).toISOString()).dia;
    if (ultimo === desde.dia) return diaEntero(desde.dia, hoy);
    const mismoMes = ultimo.slice(0, 7) === desde.dia.slice(0, 7);
    return `${numero(desde.dia)}${mismoMes ? "" : ` ${mes(desde.dia, hoy)}`} al ${numero(ultimo)} ${mes(ultimo, hoy)}`;
  }
  if (desde.dia === hasta.dia) return `${diaEntero(desde.dia, hoy)}, ${desde.hora} a ${hasta.hora}`;
  return `${numero(desde.dia)} ${mes(desde.dia, hoy)} ${desde.hora} al ${numero(hasta.dia)} ${mes(hasta.dia, hoy)} ${hasta.hora}`;
}
