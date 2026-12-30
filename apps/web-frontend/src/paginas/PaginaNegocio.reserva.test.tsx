import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  asentar,
  errorDePrueba,
  huecosDePrueba,
  huecosNegocioDePrueba,
  IDS,
  instalarBackend,
  negocioConEquipo,
  negocioDePrueba,
  retenida,
  type RespuestaFalsa,
} from "../test/falsoBackend";

const SLUG = "barberia-del-centro";
const RUTA_NEGOCIO = `GET /negocios/${SLUG}`;
const RUTA_HUECOS = `GET /negocios/${SLUG}/huecos`;

/** "Hoy" del negocio en las pruebas: jueves 17 de diciembre de 2026, 15:00 en Buenos Aires. */
const AHORA = new Date("2026-12-17T15:00:00-03:00");

function abrir() {
  return render(
    <MemoryRouter initialEntries={[`/${SLUG}`]}>
      <App />
    </MemoryRouter>,
  );
}

/** Responde los horarios según el profesional pedido; los que no figuran no tienen horarios. */
function huecosPorProfesional(porProfesional: Record<string, string[] | RespuestaFalsa>) {
  return (url: string): RespuestaFalsa => {
    const id = new URL(url).searchParams.get("profesional_id") ?? "";
    const respuesta = porProfesional[id] ?? [];
    return Array.isArray(respuesta) ? { cuerpo: huecosDePrueba(respuesta) } : respuesta;
  };
}

function consultas(llamadas: { clave: string; url: string }[]) {
  return llamadas.filter((l) => l.clave === RUTA_HUECOS).map((l) => new URL(l.url).searchParams);
}

async function elegir(nombre: string | RegExp) {
  await userEvent.click(await screen.findByRole("radio", { name: nombre }));
}

const resumen = () => screen.getByRole("region", { name: "Tu turno" });

/** Vuelve a abrir un paso ya elegido (queda colapsado). */
async function cambiar(paso: "servicio" | "profesional") {
  await userEvent.click(screen.getByRole("button", { name: `Cambiar ${paso}` }));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});

afterEach(() => {
  vi.useRealTimers();
  document.title = "";
});

describe("página del negocio: encabezado y datos", () => {
  it("muestra nombre, dirección, quiénes atienden y los servicios con precio y duración", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }] });
    abrir();
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
    expect(screen.getByText("Belgrano 1234, Rosario")).toBeInTheDocument();
    expect(screen.getByText(/Lucía Fernández, Mateo Ruiz, Sofía Paz/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Corte de pelo 30 min · $ 8.500" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Color 1 h 30 min · $ 24.000,50" })).toBeInTheDocument();
    // Un precio de cero no se muestra como "$ 0": dice "Consultar".
    expect(screen.getByRole("radio", { name: "Peinado 1 h · Consultar" })).toBeInTheDocument();
  });

  it("con más de cuatro profesionales dice cuántos más hay", async () => {
    const profesionales = Array.from({ length: 7 }, (_, i) => ({ id: `id-${i}`, nombre: `Profesional ${i + 1}`, servicios: [] }));
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ profesionales }) }] });
    abrir();
    expect(await screen.findByText(/Profesional 1, Profesional 2, Profesional 3, Profesional 4 y 3 más/)).toBeInTheDocument();
  });

  it("un negocio sin dirección ni profesionales muestra solo lo que tiene", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ direccion: null, profesionales: [] }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" });
    expect(screen.queryByText(/Atienden/)).not.toBeInTheDocument();
    expect(document.querySelector(".direccion")).toBeNull();
  });

  it("una dirección en blanco no deja una línea vacía", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ direccion: "   " }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(document.querySelector(".direccion")).toBeNull();
  });

  it("una dirección ya guardada con links o HTML se muestra como texto, sin enlazar", async () => {
    const direccion = 'Visitá https://ejemplo.com o www.ejemplo.com <a href="https://x.test">acá</a>';
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ direccion }) }] });
    abrir();
    const linea = await screen.findByText(direccion);
    expect(linea).toBeInTheDocument();
    expect(document.querySelector(".direccion")).toHaveTextContent(direccion);
    expect(document.querySelector(".direccion a")).toBeNull();
    expect(document.querySelector(".direccion [href]")).toBeNull();
  });

  it("un nombre larguísimo y muchos servicios se muestran completos", async () => {
    const nombre = "Peluquería y Estética Integral de la Señora María Esperanza Fernández de la Vega y Asociados";
    const servicios = Array.from({ length: 30 }, (_, i) => ({
      id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
      nombre: `Servicio número ${i + 1} con un nombre bastante largo para probar el ajuste de línea`,
      articulo: "un" as const,
      duracion_minutos: 15 + i,
      precio: 1000 * (i + 1),
      profesionales: [IDS.lucia],
    }));
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo({ nombre, servicios }) }] });
    abrir();
    expect(await screen.findByRole("heading", { level: 1, name: nombre })).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(30);
  });

  it("un negocio sin servicios lo dice y no consulta horarios", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ servicios: [], profesionales: [] }) }] });
    abrir();
    expect(await screen.findByText(/todavía no tiene servicios para reservar por internet/)).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA_HUECOS)).toBe(0);
  });

  it("un servicio sin profesionales aparece deshabilitado y no se puede elegir", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }] });
    abrir();
    const masaje = await screen.findByRole("radio", { name: /Masaje.*Sin profesionales por ahora/ });
    expect(masaje).toBeDisabled();
  });
});

describe("página del negocio: logo", () => {
  it("muestra el logo con su texto alternativo", async () => {
    const logo = "https://tpbvxikgynwqvwsrjuyx.supabase.co/storage/v1/object/public/logos/negocio/logo.png";
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ logo }) }] });
    abrir();
    const imagen = await screen.findByRole("img", { name: "Logo de Barbería del Centro" });
    expect(imagen).toHaveAttribute("src", logo);
  });

  it.each([
    ["no tiene", null],
    ["no es https", "http://tpbvxikgynwqvwsrjuyx.supabase.co/logo.png"],
    ["es un javascript:", "javascript:alert(1)"],
    ["no es una dirección", "logo.png"],
  ])("si el negocio %s logo, muestra la inicial en su lugar", async (_nombre, logo) => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ logo }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(document.querySelector(".logo-inicial")).toHaveTextContent("B");
  });

  it("si el logo no carga, muestra la inicial", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ logo: "https://tpbvxikgynwqvwsrjuyx.supabase.co/roto.png" }) }] });
    abrir();
    const imagen = await screen.findByRole("img", { name: /Logo de/ });
    act(() => {
      imagen.dispatchEvent(new Event("error"));
    });
    await waitFor(() => expect(screen.queryByRole("img")).not.toBeInTheDocument());
    expect(document.querySelector(".logo-inicial")).toHaveTextContent("B");
  });
});

describe("página del negocio: colores", () => {
  const pagina = () => document.querySelector<HTMLElement>(".pagina-negocio")!;

  it("aplica los dos colores válidos como variables de estilo, con texto blanco sobre uno oscuro", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: "#0b4f8a", color_secundario: "#F5A623" }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(pagina().style.getPropertyValue("--principal")).toBe("#0B4F8A");
    expect(pagina().style.getPropertyValue("--secundario")).toBe("#F5A623");
    expect(pagina().style.getPropertyValue("--texto-principal")).toBe("#FFFFFF");
    expect(pagina().style.getPropertyValue("--texto-secundario")).toBe("#000000");
  });

  it("sobre un color principal claro usa texto negro y un acento oscuro para bordes y foco", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: "#FFEB3B" }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(pagina().style.getPropertyValue("--texto-principal")).toBe("#000000");
    expect(pagina().style.getPropertyValue("--acento")).not.toBe("#FFEB3B");
  });

  it.each(["rojo", "#12345", "#GGGGGG", "#0B4F8A;position:fixed", "url(https://x.test/a.png)", "expression(alert(1))"])(
    "un color inválido (%s) cae a los colores por defecto y nunca llega al estilo",
    async (invalido) => {
      instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: invalido, color_secundario: invalido }) }] });
      abrir();
      await screen.findByRole("heading", { level: 1 });
      expect(pagina().style.getPropertyValue("--principal")).toBe("#3A1FC4");
      expect(pagina().style.getPropertyValue("--secundario")).toBe("#FFD84D");
      expect(pagina().getAttribute("style") ?? "").not.toContain(invalido);
    },
  );

  it("el pie toma el color del negocio y la marca de la cabecera conserva el suyo", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: "#0b4f8a" }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getByRole("contentinfo").style.getPropertyValue("--ui-acento")).toBe("#0B4F8A");
    expect(document.querySelector(".cabecera")).not.toHaveAttribute("style");
  });

  it("un negocio sin colores usa los colores por defecto", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: null, color_secundario: null }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(pagina().style.getPropertyValue("--principal")).toBe("#3A1FC4");
  });
});

describe("página del negocio: elegir servicio, profesional, día y hora", () => {
  const HORARIOS = {
    [IDS.lucia]: ["2026-12-18T10:00:00-03:00", "2026-12-18T15:30:00-03:00", "2026-12-21T09:00:00-03:00"],
    [IDS.mateo]: ["2026-12-18T10:00:00-03:00", "2026-12-18T20:00:00-03:00"],
  };

  it("al principio dice qué falta elegir y no consulta horarios", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(resumen()).toHaveTextContent("Falta elegir el servicio.");
    expect(screen.getAllByText("Primero elegí un servicio.")).toHaveLength(2);
    expect(backend.cuantas(RUTA_HUECOS)).toBe(0);
  });

  it("con varios profesionales ofrece 'Cualquiera' y los del servicio, y todavía no pide horarios", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }] });
    abrir();
    await elegir(/Corte de pelo/);
    expect(screen.getByRole("radio", { name: /Cualquiera/ })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Lucía Fernández" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Mateo Ruiz" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Sofía Paz" })).not.toBeInTheDocument();
    expect(screen.getByText("Elegí con quién querés atenderte.")).toBeInTheDocument();
    expect(resumen()).toHaveTextContent("Falta elegir el profesional.");
    expect(backend.cuantas(RUTA_HUECOS)).toBe(0);
  });

  it("un servicio con un solo profesional lo deja elegido y pide sus horarios", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    // El paso queda hecho, sin nada para cambiar.
    expect(screen.getByRole("region", { name: "Profesional" })).toHaveTextContent("Lucía Fernández");
    expect(screen.queryByRole("button", { name: "Cambiar profesional" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Cualquiera/ })).not.toBeInTheDocument();
    expect(consultas(backend.llamadas)).toHaveLength(1);
  });

  it("pide los horarios de un profesional de hoy a 30 días adelante, en el calendario del negocio, con la cookie", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Mateo Ruiz");
    await screen.findByRole("radio", { name: "10:00" });
    const [consulta] = consultas(backend.llamadas);
    expect(Object.fromEntries(consulta!)).toEqual({
      servicio_id: IDS.corte,
      profesional_id: IDS.mateo,
      desde: "2026-12-17",
      hasta: "2027-01-16",
    });
    expect(backend.llamadas.at(-1)?.credentials).toBe("include");
  });

  it("muestra un estado de carga mientras espera y luego el primer día con horarios, por franjas", async () => {
    const consulta = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: consulta.manejar,
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Mateo Ruiz");
    expect(await screen.findByRole("status")).toHaveTextContent("Buscando horarios");
    await consulta.soltar({ cuerpo: huecosDePrueba(HORARIOS[IDS.mateo]) });
    expect(await screen.findByRole("heading", { level: 3, name: "Horarios del viernes 18 de diciembre" })).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Mañana" })).toContainElement(screen.getByRole("radio", { name: "10:00" }));
    expect(screen.getByRole("group", { name: "Noche" })).toContainElement(screen.getByRole("radio", { name: "20:00" }));
    expect(screen.queryByRole("group", { name: "Tarde" })).not.toBeInTheDocument();
  });

  it("la tira de días arranca hoy en el calendario del negocio y marca los días sin horarios", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    await screen.findByRole("radio", { name: "10:00" });
    const dias = within(screen.getByRole("group", { name: "Día" })).getAllByRole("radio");
    expect(dias).toHaveLength(31);
    expect(dias[0]).toHaveAccessibleName("jueves 17 de diciembre, sin horarios");
    expect(dias[1]).toHaveAccessibleName("viernes 18 de diciembre");
    expect(dias[1]).toBeChecked();
    expect(dias[30]).toHaveAccessibleName("sábado 16 de enero, sin horarios");
  });

  it("elegir un horario muestra el resumen y el botón para reservarlo", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    expect(resumen()).toHaveTextContent("Falta elegir el día y el horario.");
    await elegir("15:30");
    expect(resumen()).toHaveTextContent("Color (1 h 30 min, $ 24.000,50)");
    expect(resumen()).toHaveTextContent("Lucía Fernández");
    expect(resumen()).toHaveTextContent("viernes 18 de diciembre, 15:30 hs");
    expect(within(resumen()).getByRole("button", { name: "Reservar este horario" })).toBeEnabled();
    expect(screen.getByRole("radio", { name: "15:30" })).toBeChecked();
  });

  it("cambiar de día cambia las horas mostradas y conserva la elección hasta que se elige otra", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    await elegir("10:00");
    await elegir("lunes 21 de diciembre");
    expect(await screen.findByRole("heading", { level: 3, name: "Horarios del lunes 21 de diciembre" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "10:00" })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "09:00" })).not.toBeChecked();
    expect(resumen()).toHaveTextContent("viernes 18 de diciembre, 10:00 hs");
  });

  it("un día sin horarios lo dice y ofrece ir al próximo día con horarios", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    await screen.findByRole("radio", { name: "10:00" });
    await elegir("sábado 19 de diciembre, sin horarios");
    expect(screen.getByText("No hay horarios libres ese día.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver el lunes 21 de diciembre" }));
    expect(await screen.findByRole("radio", { name: "09:00" })).toBeInTheDocument();
    expect(screen.queryByText("No hay horarios libres ese día.")).not.toBeInTheDocument();
  });

  it("después del último día con horarios no ofrece ir a uno posterior", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    await screen.findByRole("radio", { name: "10:00" });
    await elegir("martes 22 de diciembre, sin horarios");
    expect(screen.getByText("No hay horarios libres ese día.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Ver el/ })).not.toBeInTheDocument();
  });

  it("sin ningún horario en los 31 días dice que no hay y no deja elegir un día", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: () => ({ cuerpo: huecosDePrueba([]) }) });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByText(/No hay horarios libres en los próximos 31 días/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    expect(resumen()).toHaveTextContent("Falta elegir el día y el horario.");
  });

  it("'Ver más fechas' pide los 31 días siguientes, agrega los días y desaparece al llegar al último día reservable", async () => {
    const backend = instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => {
        const desde = new URL(url).searchParams.get("desde");
        if (desde === "2026-12-17") return { cuerpo: huecosNegocioDePrueba([], { limiteAlcanzado: false, ultimaFecha: "2027-03-17" }) };
        if (desde === "2027-01-17") return { cuerpo: huecosNegocioDePrueba(["2027-01-20T10:00:00-03:00"], { limiteAlcanzado: false, ultimaFecha: "2027-03-17" }) };
        return { cuerpo: huecosNegocioDePrueba(["2027-03-17T11:00:00-03:00"], { limiteAlcanzado: true, ultimaFecha: "2027-03-17" }) };
      },
    });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByText(/No hay horarios libres en los próximos 31 días/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /miércoles 20 de enero/ })).toBeChecked();
    expect(Object.fromEntries(consultas(backend.llamadas)[1]!)).toMatchObject({ desde: "2027-01-17", hasta: "2027-02-16" });

    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByText(/el último día para reservar es el miércoles 17 de marzo/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
    expect(consultas(backend.llamadas)).toHaveLength(3);
    // Lo cargado antes sigue ahí y el horario nuevo se puede elegir.
    await userEvent.click(screen.getByRole("radio", { name: /miércoles 17 de marzo/ }));
    expect(screen.getByRole("radio", { name: "11:00" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /miércoles 20 de enero/ })).toBeInTheDocument();
  });

  it("un error de red al pedir más fechas conserva lo cargado y deja reintentar", async () => {
    let intentos = 0;
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => {
        if (new URL(url).searchParams.get("desde") === "2026-12-17") return { cuerpo: huecosNegocioDePrueba(["2026-12-18T10:00:00-03:00"]) };
        intentos++;
        return intentos <= 2 ? errorDePrueba(500, "error_interno") : { cuerpo: huecosNegocioDePrueba(["2027-01-20T09:00:00-03:00"], { limiteAlcanzado: true, ultimaFecha: "2027-03-17" }) };
      },
    });
    abrir();
    await elegir(/Color/);
    await screen.findByRole("radio", { name: "10:00" });
    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado.");
    expect(screen.getByRole("radio", { name: "10:00" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByText(/el último día para reservar/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("el horario del backend con otro desfase (UTC) se ve en la hora del negocio", async () => {
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      // 01:30 UTC del 18 es el 17 a las 22:30 en Buenos Aires.
      [RUTA_HUECOS]: () => ({
        cuerpo: { zona_horaria: "America/Argentina/Buenos_Aires", huecos: [{ inicio: "2026-12-18T01:30:00Z", fin: "2026-12-18T02:00:00Z" }] },
      }),
    });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("heading", { level: 3, name: "Horarios del jueves 17 de diciembre" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "22:30" })).toBeInTheDocument();
  });

  it("con el navegador en otra zona horaria se ven las horas del negocio", async () => {
    const original = process.env["TZ"];
    process.env["TZ"] = "Asia/Tokyo";
    try {
      expect(new Date("2026-12-18T01:30:00Z").getHours()).toBe(10);
      instalarBackend({
        [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
        [RUTA_HUECOS]: huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00", "2026-12-18T23:30:00-03:00"] }),
      });
      abrir();
      await elegir(/Color/);
      expect(await screen.findByRole("heading", { level: 3, name: "Horarios del viernes 18 de diciembre" })).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: "10:00" })).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: "23:30" })).toBeInTheDocument();
      await elegir("23:30");
      expect(resumen()).toHaveTextContent("viernes 18 de diciembre, 23:30 hs");
    } finally {
      if (original === undefined) delete process.env["TZ"];
      else process.env["TZ"] = original;
    }
  });

  it("no pone nada de la elección en la dirección de la página", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    await elegir(/Color/);
    await elegir("10:00");
    expect(document.location.search).toBe("");
    expect(document.location.hash).toBe("");
  });

  it("se puede elegir con el teclado: los grupos son radios nativos con su etiqueta", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });
    abrir();
    const primero = await screen.findByRole("radio", { name: /Corte de pelo/ });
    primero.focus();
    await userEvent.keyboard(" ");
    expect(primero).toBeChecked();
    expect(screen.getByRole("group", { name: "Servicio" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Profesional" })).toBeInTheDocument();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("radio", { name: /Color/ })).toBeChecked();
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
  });
});

describe("página del negocio: pasos colapsados", () => {
  const conHorarios = () =>
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T15:30:00-03:00"], [IDS.mateo]: ["2026-12-18T10:00:00-03:00"] }) });

  it("al elegir con el puntero el paso se colapsa en lo elegido y el foco pasa al siguiente", async () => {
    conHorarios();
    abrir();
    await elegir(/Corte de pelo/);
    expect(screen.queryByRole("group", { name: "Servicio" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Servicio" })).toHaveTextContent("Corte de pelo · 30 min · $ 8.500");
    expect(screen.getByRole("heading", { name: "Elegí con quién" })).toHaveFocus();
    await elegir("Mateo Ruiz");
    expect(screen.getByRole("region", { name: "Profesional" })).toHaveTextContent("Mateo Ruiz");
    expect(screen.getByRole("heading", { name: "Elegí el día y la hora" })).toHaveFocus();
  });

  it("'Cambiar' reabre el paso con la elección marcada y con foco; 'Listo' lo cierra sin perder el horario", async () => {
    conHorarios();
    abrir();
    await elegir(/Color/);
    await elegir("15:30");
    await cambiar("servicio");
    expect(screen.getByRole("radio", { name: /Color/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Color/ })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Listo" }));
    expect(screen.queryByRole("group", { name: "Servicio" })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "15:30" })).toBeChecked();
    expect(resumen()).toHaveTextContent("viernes 18 de diciembre, 15:30 hs");
  });

  const barra = () => resumen().querySelector(".resumen-linea");

  it.each(["America/Argentina/Buenos_Aires", "Asia/Tokyo"])(
    "la barra del celular dice el turno en la hora del negocio y aparece solo con el turno completo (navegador en %s)",
    async (zonaDelNavegador) => {
      const original = process.env["TZ"];
      process.env["TZ"] = zonaDelNavegador;
      try {
        // Las 23:30 del viernes en el negocio ya son sábado en Tokio.
        instalarBackend({
          [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
          [RUTA_HUECOS]: huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T23:30:00-03:00"] }),
        });
        abrir();
        await screen.findByRole("radio", { name: /Color/ });
        expect(resumen()).not.toHaveClass("resumen-listo");
        expect(barra()).toBeNull();

        await elegir(/Color/);
        await screen.findByRole("radio", { name: "23:30" });
        expect(resumen()).not.toHaveClass("resumen-listo");
        expect(barra()).toBeNull();

        await elegir("23:30");
        expect(resumen()).toHaveClass("resumen-listo");
        expect(barra()?.textContent).toBe("vie 18/12 · 23:30 · Color · $ 24.000,50");

        await cambiar("servicio");
        await elegir(/Corte de pelo/);
        expect(resumen()).not.toHaveClass("resumen-listo");
        expect(barra()).toBeNull();
      } finally {
        if (original === undefined) delete process.env["TZ"];
        else process.env["TZ"] = original;
      }
    },
  );

  it("al elegir con el teclado el paso no se colapsa y el foco no se mueve", async () => {
    conHorarios();
    abrir();
    const corte = await screen.findByRole("radio", { name: /Corte de pelo/ });
    corte.focus();
    await userEvent.keyboard(" ");
    expect(corte).toHaveFocus();
    expect(screen.getByRole("group", { name: "Servicio" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Listo" })).toBeInTheDocument();
  });
});

describe("página del negocio: 'Cualquiera'", () => {
  it("pide los horarios de cada profesional del servicio y junta los que coinciden", async () => {
    const backend = instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: huecosPorProfesional({
        [IDS.lucia]: ["2026-12-18T10:00:00-03:00", "2026-12-18T11:00:00-03:00"],
        [IDS.mateo]: ["2026-12-18T10:00:00-03:00", "2026-12-18T12:00:00-03:00"],
      }),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir(/Cualquiera/);
    expect(await screen.findByRole("radio", { name: "12:00" })).toBeInTheDocument();
    expect(consultas(backend.llamadas).map((c) => c.get("profesional_id")).sort()).toEqual([IDS.lucia, IDS.mateo].sort());
    expect(screen.getAllByRole("radio", { name: "10:00" })).toHaveLength(1);
    const horas = within(screen.getByRole("heading", { level: 3 }).parentElement!).getAllByRole("radio");
    expect(horas).toHaveLength(3);

    await elegir("10:00");
    expect(resumen()).toHaveTextContent("DisponiblesLucía Fernández, Mateo Ruiz");
    await elegir("12:00");
    expect(resumen()).toHaveTextContent("ProfesionalMateo Ruiz");
  });

  it("nunca tiene más de tres pedidos de horarios en vuelo", async () => {
    const profesionales = Array.from({ length: 8 }, (_, i) => ({
      id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
      nombre: `Profesional ${i + 1}`,
      servicios: [IDS.corte],
    }));
    const servicio = { id: IDS.corte, nombre: "Corte de pelo", articulo: "un" as const, duracion_minutos: 30, precio: 8500, profesionales: profesionales.map((p) => p.id) };
    let enVuelo = 0;
    let maximo = 0;
    let pedidos = 0;
    // Todos los pedidos esperan la misma puerta; el test la abre cuando ya hay tres en vuelo.
    const puerta = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ servicios: [servicio], profesionales }) }],
      [RUTA_HUECOS]: async () => {
        pedidos++;
        enVuelo++;
        maximo = Math.max(maximo, enVuelo);
        const respuesta = await puerta.manejar();
        enVuelo--;
        return respuesta;
      },
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir(/Cualquiera/);
    await waitFor(() => expect(enVuelo).toBe(3));
    await puerta.soltar({ cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) });
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(pedidos).toBe(8);
    expect(maximo).toBe(3);
    await elegir("10:00");
    expect(resumen()).toHaveTextContent("DisponiblesProfesional 1, Profesional 2");
  });

  it("si un profesional falla muestra los horarios de los demás y avisa que faltan; reintentar los completa", async () => {
    let mateoFalla = true;
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) =>
        new URL(url).searchParams.get("profesional_id") === IDS.mateo && mateoFalla
          ? errorDePrueba(503, "servicio_ocupado", { "Retry-After": "2" })
          : huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"], [IDS.mateo]: ["2026-12-18T12:00:00-03:00"] })(url),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir(/Cualquiera/);
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos consultar los horarios de Mateo Ruiz (del 17 de dic al 16 de ene): puede que falten algunos.");
    expect(screen.queryByRole("radio", { name: "12:00" })).not.toBeInTheDocument();
    mateoFalla = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "12:00" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si fallan todos, es un error con reintentar", async () => {
    let falla = true;
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (falla ? errorDePrueba(500, "error_interno") : huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"] })(url)),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir(/Cualquiera/);
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado.");
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    falla = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
  });
});

describe("página del negocio: revalidar el horario elegido al volver a consultar", () => {
  /** Lucía siempre responde con `deLucia`; Mateo falla la primera vez y después responde con `deMateo`. */
  function conReintento(deLucia: string[][], deMateo: string[]) {
    let lucia = 0;
    let fallosDeMateo = 0;
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => {
        if (new URL(url).searchParams.get("profesional_id") === IDS.mateo) {
          // La primera consulta y su reintento fallan.
          if (fallosDeMateo < 2) {
            fallosDeMateo++;
            return errorDePrueba(503, "servicio_ocupado");
          }
          return { cuerpo: huecosDePrueba(deMateo) };
        }
        return { cuerpo: huecosDePrueba(deLucia[Math.min(lucia++, deLucia.length - 1)] ?? []) };
      },
    });
  }

  async function elegirDiezConAvisoParcial() {
    abrir();
    await elegir(/Corte de pelo/);
    await elegir(/Cualquiera/);
    await screen.findByRole("alert");
    await elegir("10:00");
    expect(resumen()).toHaveTextContent("ProfesionalLucía Fernández");
  }

  it("si el horario sigue libre se conserva y se actualizan sus profesionales", async () => {
    const lucia = ["2026-12-18T10:00:00-03:00", "2026-12-18T11:00:00-03:00"];
    conReintento([lucia], ["2026-12-18T10:00:00-03:00"]);
    await elegirDiezConAvisoParcial();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(resumen()).toHaveTextContent("DisponiblesLucía Fernández, Mateo Ruiz"));
    expect(screen.queryByText(/ya no está libre/)).not.toBeInTheDocument();
  });

  it("si el horario ya no está libre se limpia la elección y se avisa", async () => {
    conReintento([["2026-12-18T10:00:00-03:00", "2026-12-18T11:00:00-03:00"], ["2026-12-18T11:00:00-03:00"]], ["2026-12-18T12:00:00-03:00"]);
    await elegirDiezConAvisoParcial();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("El horario que habías elegido ya no está libre. Elegí otro.")).toBeInTheDocument();
    expect(resumen()).toHaveTextContent("Falta elegir el día y el horario.");
    expect(resumen()).not.toHaveTextContent("10:00 hs");
    // Al elegir otro horario el aviso desaparece.
    await elegir("11:00");
    expect(screen.queryByText(/ya no está libre/)).not.toBeInTheDocument();
    expect(resumen()).toHaveTextContent("11:00 hs");
  });
});

describe("página del negocio: errores al pedir horarios", () => {
  it.each([
    ["404 no_encontrado", errorDePrueba(404, "no_encontrado"), /servicio o profesional ya no está disponible/],
    ["404 no_disponible", errorDePrueba(404, "no_disponible"), /dejó de estar disponible/],
    ["422 fecha_fuera_de_rango", errorDePrueba(422, "fecha_fuera_de_rango"), /fechas ya no se pueden consultar/],
    ["422 fecha_invalida", errorDePrueba(422, "fecha_invalida"), /No pudimos cargar los horarios/],
    ["422 rango_invalido", errorDePrueba(422, "rango_invalido"), /No pudimos cargar los horarios/],
    ["422 rango_demasiado_grande", errorDePrueba(422, "rango_demasiado_grande"), /No pudimos cargar los horarios/],
    ["422 parametros_invalidos", errorDePrueba(422, "parametros_invalidos"), /No pudimos cargar los horarios/],
    ["500 error_interno", errorDePrueba(500, "error_interno"), /Algo salió mal de nuestro lado/],
    ["503 base_no_disponible", errorDePrueba(503, "base_no_disponible", { "Retry-After": "7" }), /Probá de nuevo en 7 segundos/],
    ["503 servicio_ocupado", errorDePrueba(503, "servicio_ocupado"), /mucha gente consultando a la vez/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s: mensaje claro y Reintentar que vuelve a pedir", async (_nombre, error, mensaje) => {
    const backend = instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      // Un error de servidor se reintenta una vez solo (fallan el pedido y su reintento); uno del pedido (4xx), no.
      [RUTA_HUECOS]: [...((error.status ?? 200) >= 500 ? [error, error] : [error]), { cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) }],
    });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByText("Mensaje del servidor.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(consultas(backend.llamadas)).toHaveLength((error.status ?? 200) >= 500 ? 3 : 2);
  });

  it("sin conexión lo dice y reintentar funciona", async () => {
    let cortada = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string) => {
        const url = new URL(String(entrada));
        if (url.pathname.endsWith("/huecos")) {
          if (cortada) throw new TypeError("Failed to fetch");
          return new Response(JSON.stringify(huecosDePrueba(["2026-12-18T10:00:00-03:00"])), { status: 200 });
        }
        return new Response(JSON.stringify(negocioConEquipo()), { status: 200 });
      }),
    );
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    cortada = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
  });

  it("una respuesta de horarios que no es JSON es un error con reintentar", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string) =>
        new URL(String(entrada)).pathname.endsWith("/huecos")
          ? new Response("<html>Bad Gateway</html>", { status: 200 })
          : new Response(JSON.stringify(negocioConEquipo()), { status: 200 }),
      ),
    );
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar los horarios");
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeEnabled();
  });
});

describe("página del negocio: cambiar una elección", () => {
  const horarios = huecosPorProfesional({
    [IDS.lucia]: ["2026-12-18T10:00:00-03:00"],
    [IDS.mateo]: ["2026-12-18T11:00:00-03:00"],
    [IDS.sofia]: ["2026-12-19T09:00:00-03:00"],
  });

  it("cambiar de profesional limpia el horario elegido y pide los del nuevo", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: horarios });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Lucía Fernández");
    await elegir("10:00");
    expect(resumen()).toHaveTextContent("10:00 hs");
    await cambiar("profesional");
    await elegir("Mateo Ruiz");
    expect(await screen.findByRole("radio", { name: "11:00" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "10:00" })).not.toBeInTheDocument();
    expect(resumen()).toHaveTextContent("Falta elegir el día y el horario.");
    expect(consultas(backend.llamadas).map((c) => c.get("profesional_id"))).toEqual([IDS.lucia, IDS.mateo]);
  });

  it("cambiar de servicio limpia profesional, día y horario", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: horarios });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Mateo Ruiz");
    await elegir("11:00");
    await cambiar("servicio");
    await elegir(/Peinado/);
    expect(screen.getByRole("radio", { name: "Mateo Ruiz" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Sofía Paz" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "11:00" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    expect(screen.getByText("Elegí con quién querés atenderte.")).toBeInTheDocument();
    expect(resumen()).toHaveTextContent("Falta elegir el profesional.");
  });

  it("volver a elegir el mismo servicio empieza de nuevo", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: horarios });
    abrir();
    await elegir(/Color/);
    await elegir("10:00");
    await cambiar("servicio");
    await elegir(/Corte de pelo/);
    await cambiar("servicio");
    await elegir(/Color/);
    expect(await screen.findByRole("radio", { name: "10:00" })).not.toBeChecked();
    expect(resumen()).toHaveTextContent("Falta elegir el día y el horario.");
  });

  it("la respuesta tardía del profesional anterior no pisa a la del nuevo", async () => {
    const lucia = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (new URL(url).searchParams.get("profesional_id") === IDS.lucia ? lucia.manejar() : horarios(url)),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Lucía Fernández");
    expect(await screen.findByRole("status")).toBeInTheDocument();
    await cambiar("profesional");
    await elegir("Mateo Ruiz");
    expect(await screen.findByRole("radio", { name: "11:00" })).toBeInTheDocument();
    await lucia.soltar({ cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) });
    await asentar();
    expect(screen.queryByRole("radio", { name: "10:00" })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "11:00" })).toBeInTheDocument();
  });

  it("la respuesta tardía del servicio anterior no pisa a la del nuevo", async () => {
    const corte = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (new URL(url).searchParams.get("servicio_id") === IDS.corte ? corte.manejar() : horarios(url)),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Lucía Fernández");
    await screen.findByRole("status");
    await cambiar("servicio");
    await elegir(/Color/); // un solo profesional: queda elegido y consulta enseguida
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    await corte.soltar({ cuerpo: huecosDePrueba(["2026-12-18T13:00:00-03:00"]) });
    await asentar();
    expect(screen.queryByRole("radio", { name: "13:00" })).not.toBeInTheDocument();
  });

  it("un error tardío del profesional anterior no pisa los horarios del nuevo", async () => {
    const lucia = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (new URL(url).searchParams.get("profesional_id") === IDS.lucia ? lucia.manejar() : horarios(url)),
    });
    abrir();
    await elegir(/Corte de pelo/);
    await elegir("Lucía Fernández");
    await screen.findByRole("status");
    await cambiar("profesional");
    await elegir("Mateo Ruiz");
    await screen.findByRole("radio", { name: "11:00" });
    await lucia.soltar(errorDePrueba(500, "error_interno"));
    await asentar();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "11:00" })).toBeInTheDocument();
  });
});

describe("página del negocio: cambio de día a medianoche", () => {
  beforeEach(() => {
    vi.useRealTimers();
    vi.useFakeTimers({ now: new Date("2026-12-17T23:59:30-03:00"), shouldAdvanceTime: true });
  });

  it("pasada la medianoche del negocio vuelve a consultar con el día nuevo, aunque el navegador esté en otra zona", async () => {
    const original = process.env["TZ"];
    process.env["TZ"] = "Asia/Tokyo";
    try {
      const backend = instalarBackend({
        [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
        [RUTA_HUECOS]: huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"] }),
      });
      abrir();
      await elegir(/Color/);
      await screen.findByRole("radio", { name: "10:00" });
      expect(consultas(backend.llamadas).map((c) => [c.get("desde"), c.get("hasta")])).toEqual([["2026-12-17", "2027-01-16"]]);
      const dias = () => within(screen.getByRole("group", { name: "Día" })).getAllByRole("radio");
      expect(dias()[0]).toHaveAccessibleName("jueves 17 de diciembre, sin horarios");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(32_000);
      });
      await waitFor(() => expect(consultas(backend.llamadas)).toHaveLength(2));
      expect(consultas(backend.llamadas)[1]?.get("desde")).toBe("2026-12-18");
      expect(consultas(backend.llamadas)[1]?.get("hasta")).toBe("2027-01-17");
      await waitFor(() => expect(dias()[0]).toHaveAccessibleName("viernes 18 de diciembre"));
      expect(dias()).toHaveLength(31);
    } finally {
      if (original === undefined) delete process.env["TZ"];
      else process.env["TZ"] = original;
    }
  });

  it("una pantalla vieja que recibe fecha_fuera_de_rango se actualiza al reintentar, con el día nuevo", async () => {
    let n = 0;
    const backend = instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) =>
        ++n === 1 ? errorDePrueba(422, "fecha_fuera_de_rango") : huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"] })(url),
    });
    abrir();
    await elegir(/Color/);
    expect(await screen.findByRole("alert")).toHaveTextContent("fechas ya no se pueden consultar");
    vi.setSystemTime(new Date("2026-12-18T00:10:00-03:00"));
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(consultas(backend.llamadas).at(-1)?.get("desde")).toBe("2026-12-18");
  });
});

describe("página del negocio: carga sin saltos", () => {
  it("mientras carga el negocio reserva el lugar del encabezado y de las opciones", () => {
    instalarBackend({ [RUTA_NEGOCIO]: () => new Promise<RespuestaFalsa>(() => {}) });
    abrir();
    expect(screen.getByRole("status")).toHaveTextContent("Cargando");
    expect(document.querySelectorAll(".esqueleto").length).toBeGreaterThanOrEqual(3);
  });
});
