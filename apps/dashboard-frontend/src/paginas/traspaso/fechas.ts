import { diaDe, horaDe } from "../../compartido/turnos/fechas";

const formato = (dia: string, opciones: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("es-AR", { ...opciones, timeZone: "UTC" }).format(new Date(`${dia}T00:00:00Z`)).replaceAll(".", "").replace(",", "");

const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** "Martes 5 de enero" (encabezado de un día). */
export const diaLargo = (dia: string) => conMayuscula(formato(dia, { weekday: "long", day: "numeric", month: "long" }));

/** "Mar 5 ene · 15:00". */
export function diaMesYHora(iso: string): string {
  const dia = diaDe(iso);
  return `${conMayuscula(formato(dia, { weekday: "short" }))} ${Number(dia.slice(8, 10))} ${formato(dia, { month: "short" }).slice(0, 3)} · ${horaDe(iso)}`;
}
