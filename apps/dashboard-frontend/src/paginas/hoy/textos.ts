import type { Hueco, SinAtencion, TareaDeHoy } from "../../api/tiposDeHoy";
import { cuando, diaCorto, diaDe, horaDe } from "../../compartido/turnos/fechas";

export interface TextosDeTarea {
  cifra: string;
  titulo: string;
  detalle: string;
  boton: "Revisar" | "Avisarles" | "Recordarles" | "Escribirle";
}

const cuantos = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`;

/** Lo que dice el talón de cada tarea; `null` si a la tarea le falta el dato del que habla. */
export function textosDeTarea(tarea: Exclude<TareaDeHoy, SinAtencion>, hueco: Hueco | null, ahora: string): TextosDeTarea | null {
  switch (tarea.tipo) {
    case "aprobar": {
      const partes = [
        tarea.turnos_nuevos > 0 ? cuantos(tarea.turnos_nuevos, "turno nuevo", "turnos nuevos") : null,
        tarea.cambios > 0 ? cuantos(tarea.cambios, "cambio", "cambios") : null,
      ].filter((p) => p !== null);
      return {
        cifra: String(tarea.cantidad),
        titulo: tarea.cantidad === 1 ? "pedido espera tu OK" : "pedidos esperan tu OK",
        detalle: `${partes.join(" y ")}. El primero vence ${cuando(tarea.vence_at, Date.parse(ahora))}.`,
        boton: "Revisar",
      };
    }
    case "hueco":
      return hueco === null
        ? null
        : {
            cifra: horaDe(hueco.start_at),
            titulo: `hueco libre con ${hueco.professional_name}`,
            detalle: `${cuantos(tarea.cantidad, "persona", "personas")} en lista de espera.`,
            boton: "Avisarles",
          };
    case "confirmar":
      return {
        cifra: String(tarea.cantidad),
        titulo: "sin confirmar",
        detalle: tarea.cantidad === 1 ? "Tiene turno hoy." : "Tienen turno hoy.",
        boton: "Recordarles",
      };
    case "recuperar": {
      const cliente = tarea.destinatarios[0];
      if (!cliente) return null;
      const { dias_desde_ultima: dias, intervalo_dias: cada } = cliente;
      const semanas = Math.round(cada / 7);
      const intervalo = cada < 14 ? (cada === 7 ? "semana" : cuantos(cada, "día", "días")) : `${semanas} semanas`;
      return {
        cifra: dias < 14 ? cuantos(dias, "día", "días") : `${Math.round(dias / 7)} sem.`,
        titulo: `${cliente.customer_name.trim().split(/\s+/)[0]} no vuelve`,
        detalle: `Solía venir cada ${intervalo}.`,
        boton: "Escribirle",
      };
    }
  }
}

/** La tarea de los turnos que quedaron sin quién los atienda. */
export function textosSinAtencion({ cantidad, profesionales, primero_at }: SinAtencion): { cifra: string; titulo: string; detalle: string } {
  const nombres = profesionales.map((p) => p.name);
  const deQuien = nombres.length > 1 ? `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}` : (nombres[0] ?? "");
  const primero = nombres.length > 1 ? "" : ` El primero es el ${diaCorto(diaDe(primero_at))} a las ${horaDe(primero_at)}.`;
  return {
    cifra: String(cantidad),
    titulo: cantidad === 1 ? "turno sin quién lo atienda" : "turnos sin quién los atienda",
    detalle: `De ${deQuien}.${primero}`,
  };
}
