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
import { temaNegocio, variablesDeNegocio } from "./negocio/reserva/talon/temaNegocio";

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

/** Los botones que son palabras de la frase. */
const palabra = (rotulo: "Servicio" | "Profesional" | "Día" | "Hora") => screen.findByRole("button", { name: new RegExp(`^${rotulo}: `) });
const hoja = () => within(screen.getByRole("dialog"));
const talon = () => screen.getByRole("article", { name: "Tu turno" });

async function abrirHoja(rotulo: "Servicio" | "Profesional" | "Día" | "Hora") {
  await userEvent.click(await palabra(rotulo));
}

async function elegirEnHoja(rotulo: "Servicio" | "Profesional" | "Día" | "Hora", opcion: string | RegExp) {
  await abrirHoja(rotulo);
  await userEvent.click(hoja().getByRole("button", { name: opcion }));
}

const verTodos = async () => userEvent.click(await screen.findByRole("button", { name: "Ver todos los horarios" }));
const horaElegida = (hora: string) => screen.findByRole("button", { name: `Hora: ${hora}` });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});

afterEach(() => {
  vi.useRealTimers();
  document.title = "";
});

describe("página del negocio: encabezado y datos", () => {
  it("muestra nombre, dirección, el enlace a Mis turnos y la frase con el primer servicio y el primer horario libre", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: () => ({ cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) }) });
    abrir();
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
    expect(screen.getByText("Belgrano 1234, Rosario")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    await horaElegida("10:00");
    expect(document.querySelector(".frase")).toHaveTextContent("Quiero un corte de pelo con cualquiera el viernes a las 10:00");
    expect(talon()).toHaveTextContent("10:00");
    expect(talon()).toHaveTextContent("viernes 18 de diciembre");
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeEnabled();
  });

  it("la hoja de servicios muestra precio y duración; un precio de cero dice Consultar y uno sin profesionales no se elige", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }] });
    abrir();
    await abrirHoja("Servicio");
    expect(screen.getByRole("dialog", { name: "¿Qué te hacés?" })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: /Corte de pelo.*30 min · \$ 8\.500/ })).toHaveAttribute("aria-pressed", "true");
    expect(hoja().getByRole("button", { name: /Color.*1 h 30 min · \$ 24\.000,50/ })).toBeEnabled();
    expect(hoja().getByRole("button", { name: /Peinado.*1 h · Consultar/ })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: /Masaje.*Sin profesionales por ahora/ })).toBeDisabled();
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
    await abrirHoja("Servicio");
    expect(hoja().getAllByRole("button", { name: /Servicio número/ })).toHaveLength(30);
  });

  it("sin servicios con quien atenderlos lo dice y no consulta horarios", async () => {
    const backend = instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ servicios: [], profesionales: [] }) }] });
    abrir();
    expect(await screen.findByText("Este local todavía no carga turnos online.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dale, reservar" })).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA_HUECOS)).toBe(0);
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
  ])("si el negocio %s logo, no se muestra ninguna imagen ni inicial", async (_nombre, logo) => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ logo }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(document.querySelector(".logo")).toBeNull();
  });

  it("si el logo no carga, se quita", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ logo: "https://tpbvxikgynwqvwsrjuyx.supabase.co/roto.png" }) }] });
    abrir();
    const imagen = await screen.findByRole("img", { name: /Logo de/ });
    act(() => {
      imagen.dispatchEvent(new Event("error"));
    });
    await waitFor(() => expect(screen.queryByRole("img")).not.toBeInTheDocument());
    expect(document.querySelector(".logo")).toBeNull();
  });
});

describe("página del negocio: colores", () => {
  const marco = () => document.querySelector<HTMLElement>(".pagina-cliente")!;
  const FONDO = "--negocio-fondo";

  it.each(["#111111", "#FFD400", "#FFFFFF", "#E8474C", "#0B4F8A", null])("con %s la página usa las variables del tema del negocio", async (color) => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: color }) }] });
    abrir();
    await screen.findByRole("heading", { level: 1 });
    const tema = temaNegocio(color);
    for (const [nombre, valor] of Object.entries(variablesDeNegocio(tema) as Record<string, string>)) {
      expect(marco().style.getPropertyValue(nombre), nombre).toBe(valor);
    }
    expect(marco().classList.contains("con-contorno")).toBe(tema.contorno);
  });

  it.each(["rojo", "#12345", "#GGGGGG", "#0B4F8A;position:fixed", "url(https://x.test/a.png)", "expression(alert(1))"])(
    "un color inválido (%s) cae al color por defecto y nunca llega al estilo",
    async (invalido) => {
      instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba({ color_principal: invalido, color_secundario: invalido }) }] });
      abrir();
      await screen.findByRole("heading", { level: 1 });
      expect(marco().style.getPropertyValue(FONDO)).toBe(temaNegocio(null).fondo);
      expect(marco().getAttribute("style") ?? "").not.toContain(invalido);
    },
  );
});

describe("página del negocio: la frase y sus hojas", () => {
  const HORARIOS = {
    [IDS.lucia]: ["2026-12-18T10:00:00-03:00", "2026-12-18T15:30:00-03:00", "2026-12-21T09:00:00-03:00"],
    [IDS.mateo]: ["2026-12-18T10:00:00-03:00", "2026-12-18T20:00:00-03:00"],
  };
  const conHorarios = () =>
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: huecosPorProfesional(HORARIOS) });

  it("la hoja de profesional ofrece Cualquiera y solo los del servicio", async () => {
    conHorarios();
    abrir();
    await abrirHoja("Profesional");
    expect(screen.getByRole("dialog", { name: "¿Con quién?" })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: /^Cualquiera/ })).toHaveAttribute("aria-pressed", "true");
    expect(hoja().getByRole("button", { name: "Lucía Fernández" })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: "Mateo Ruiz" })).toBeInTheDocument();
    expect(hoja().queryByRole("button", { name: "Sofía Paz" })).not.toBeInTheDocument();
  });

  it("un servicio con un solo profesional lo deja elegido y pide sus horarios", async () => {
    const backend = conHorarios();
    abrir();
    await elegirEnHoja("Servicio", /^Color/);
    await horaElegida("10:00");
    expect(await palabra("Profesional")).toHaveTextContent("Lucía Fernández");
    expect(consultas(backend.llamadas).at(-1)?.get("profesional_id")).toBe(IDS.lucia);
    await abrirHoja("Profesional");
    expect(hoja().queryByRole("button", { name: /^Cualquiera/ })).not.toBeInTheDocument();
  });

  it("pide los horarios de un profesional de hoy a 30 días adelante, en el calendario del negocio, con la cookie", async () => {
    const backend = conHorarios();
    abrir();
    await elegirEnHoja("Profesional", "Mateo Ruiz");
    await horaElegida("10:00");
    expect(Object.fromEntries(consultas(backend.llamadas).at(-1)!)).toEqual({
      servicio_id: IDS.corte,
      profesional_id: IDS.mateo,
      desde: "2026-12-17",
      hasta: "2027-01-16",
    });
    expect(backend.llamadas.at(-1)?.credentials).toBe("include");
  });

  it("mientras busca horarios lo dice y no deja reservar", async () => {
    const consulta = retenida();
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: consulta.manejar });
    abrir();
    expect(await screen.findByText("Buscando horarios…")).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeDisabled();
    await consulta.soltar({ cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) });
    await horaElegida("10:00");
    expect(screen.queryByText("Buscando horarios…")).not.toBeInTheDocument();
  });

  it("la hoja de hora muestra las del día y elegir una la pone en la frase y en el talón; Escape la cierra y devuelve el foco", async () => {
    conHorarios();
    abrir();
    await horaElegida("10:00");
    await abrirHoja("Hora");
    expect(screen.getByRole("dialog", { name: "¿A qué hora?" })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: "10:00" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(hoja().getByRole("button", { name: "20:00" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await horaElegida("20:00")).toHaveFocus();
    expect(talon()).toHaveTextContent("20:00");
    await abrirHoja("Hora");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await horaElegida("20:00")).toHaveFocus();
  });

  it("la hoja de día ofrece solo días con horarios y al cambiar de día conserva la hora si la hay", async () => {
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00", "2026-12-18T15:30:00-03:00", "2026-12-21T15:30:00-03:00"] }),
    });
    abrir();
    await elegirEnHoja("Servicio", /^Color/);
    await elegirEnHoja("Hora", "15:30");
    await abrirHoja("Día");
    expect(hoja().getAllByRole("button", { name: /de diciembre/ }).map((b) => b.textContent)).toEqual(["viernes 18 de diciembre", "lunes 21 de diciembre"]);
    await userEvent.click(hoja().getByRole("button", { name: "lunes 21 de diciembre" }));
    expect(await palabra("Día")).toHaveTextContent("lunes");
    expect(talon()).toHaveTextContent("lunes 21 de diciembre");
    expect(talon()).toHaveTextContent("15:30");
  });

  it("sin ningún horario en los 31 días lo dice y no deja reservar", async () => {
    instalarBackend({ [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: () => ({ cuerpo: huecosDePrueba([]) }) });
    abrir();
    expect(await screen.findByText("No queda lugar por ahora.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeDisabled();
    await abrirHoja("Día");
    expect(hoja().getByText(/No hay horarios libres en los próximos 31 días/)).toBeInTheDocument();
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
    const delColor = () => consultas(backend.llamadas).filter((c) => c.get("servicio_id") === IDS.color);
    abrir();
    await elegirEnHoja("Servicio", /^Color/);
    await verTodos();
    expect(await screen.findByText(/No hay horarios libres en los próximos 31 días/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /miércoles 20 de enero/ })).toBeChecked();
    expect(Object.fromEntries(delColor()[1]!)).toMatchObject({ desde: "2027-01-17", hasta: "2027-02-16" });

    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByText(/el último día para reservar es el miércoles 17 de marzo/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
    expect(delColor()).toHaveLength(3);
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
    await elegirEnHoja("Servicio", /^Color/);
    await verTodos();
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
    await horaElegida("22:30");
    expect(talon()).toHaveTextContent("jueves 17 de diciembre");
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
      await elegirEnHoja("Servicio", /^Color/);
      await horaElegida("10:00");
      await elegirEnHoja("Hora", "23:30");
      expect(talon()).toHaveTextContent("viernes 18 de diciembre");
      expect(talon()).toHaveTextContent("23:30");
    } finally {
      if (original === undefined) delete process.env["TZ"];
      else process.env["TZ"] = original;
    }
  });

  it("no pone nada de la elección en la dirección de la página", async () => {
    conHorarios();
    abrir();
    await elegirEnHoja("Hora", "20:00");
    expect(document.location.search).toBe("");
    expect(document.location.hash).toBe("");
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
    await horaElegida("10:00");
    await verTodos();
    expect(consultas(backend.llamadas).map((c) => c.get("profesional_id")).sort()).toEqual([IDS.lucia, IDS.mateo].sort());
    expect(screen.getAllByRole("radio", { name: "10:00" })).toHaveLength(1);
    const horas = within(screen.getByRole("heading", { level: 3 }).parentElement!).getAllByRole("radio");
    expect(horas).toHaveLength(3);

    // Con dos libres a esa hora queda "cualquiera"; con uno solo, su nombre.
    expect(talon()).toHaveTextContent("con cualquiera");
    await userEvent.click(screen.getByRole("radio", { name: "12:00" }));
    expect(talon()).toHaveTextContent("con Mateo Ruiz");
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
    await waitFor(() => expect(enVuelo).toBe(3));
    await puerta.soltar({ cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) });
    await horaElegida("10:00");
    expect(pedidos).toBe(8);
    expect(maximo).toBe(3);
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
    await horaElegida("10:00");
    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos consultar los horarios de Mateo Ruiz (del 17 de dic al 16 de ene): puede que falten algunos.");
    mateoFalla = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    await abrirHoja("Hora");
    expect(hoja().getByRole("button", { name: "12:00" })).toBeInTheDocument();
  });

  it("si fallan todos, es un error con reintentar", async () => {
    let falla = true;
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (falla ? errorDePrueba(500, "error_interno") : huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"] })(url)),
    });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado.");
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeDisabled();
    falla = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await horaElegida("10:00");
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
    await screen.findByRole("alert");
    await horaElegida("10:00");
    expect(talon()).toHaveTextContent("con Lucía Fernández");
  }

  it("si el horario sigue libre se conserva y se actualizan sus profesionales", async () => {
    const lucia = ["2026-12-18T10:00:00-03:00", "2026-12-18T11:00:00-03:00"];
    conReintento([lucia], ["2026-12-18T10:00:00-03:00"]);
    await elegirDiezConAvisoParcial();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(talon()).toHaveTextContent("con cualquiera"));
    expect(await horaElegida("10:00")).toBeInTheDocument();
    expect(screen.queryByText(/ya no está libre/)).not.toBeInTheDocument();
  });

  it("si el horario ya no está libre se limpia la elección y se avisa", async () => {
    conReintento([["2026-12-18T10:00:00-03:00", "2026-12-18T11:00:00-03:00"], ["2026-12-18T11:00:00-03:00"]], ["2026-12-18T12:00:00-03:00"]);
    await elegirDiezConAvisoParcial();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("El horario que habías elegido ya no está libre. Elegí otro.")).toBeInTheDocument();
    expect(await horaElegida("elegí")).toBeInTheDocument();
    expect(talon()).not.toHaveTextContent("10:00");
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeDisabled();
    // Al elegir otro horario el aviso desaparece.
    await elegirEnHoja("Hora", "11:00");
    expect(screen.queryByText(/ya no está libre/)).not.toBeInTheDocument();
    expect(talon()).toHaveTextContent("11:00");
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
      [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba() }],
      // Un error de servidor se reintenta una vez solo (fallan el pedido y su reintento); uno del pedido (4xx), no.
      [RUTA_HUECOS]: [...((error.status ?? 200) >= 500 ? [error, error] : [error]), { cuerpo: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) }],
    });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByText("Mensaje del servidor.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await horaElegida("10:00");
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
        return new Response(JSON.stringify(negocioDePrueba()), { status: 200 });
      }),
    );
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    cortada = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await horaElegida("10:00");
  });

  it("una respuesta de horarios que no es JSON es un error con reintentar", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string) =>
        new URL(String(entrada)).pathname.endsWith("/huecos")
          ? new Response("<html>Bad Gateway</html>", { status: 200 })
          : new Response(JSON.stringify(negocioDePrueba()), { status: 200 }),
      ),
    );
    abrir();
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
  const RUTAS = { [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [RUTA_HUECOS]: horarios };

  it("cambiar de profesional descarta el horario y pone el primero libre del nuevo", async () => {
    const backend = instalarBackend(RUTAS);
    abrir();
    await elegirEnHoja("Profesional", "Lucía Fernández");
    await horaElegida("10:00");
    await elegirEnHoja("Profesional", "Mateo Ruiz");
    await horaElegida("11:00");
    expect(talon()).not.toHaveTextContent("10:00");
    expect(consultas(backend.llamadas).at(-1)?.get("profesional_id")).toBe(IDS.mateo);
  });

  it("cambiar de servicio vuelve a Cualquiera y busca de nuevo", async () => {
    instalarBackend(RUTAS);
    abrir();
    await elegirEnHoja("Profesional", "Mateo Ruiz");
    await horaElegida("11:00");
    await elegirEnHoja("Servicio", /^Peinado/);
    expect(await palabra("Profesional")).toHaveTextContent("cualquiera");
    await abrirHoja("Profesional");
    expect(hoja().getByRole("button", { name: "Sofía Paz" })).toHaveAttribute("aria-pressed", "false");
  });

  it.each([
    ["profesional", IDS.lucia, "profesional_id"],
    ["servicio", IDS.corte, "servicio_id"],
  ])("la respuesta tardía del %s anterior no pisa a la del nuevo", async (cual, lenta, parametro) => {
    const tardia = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (new URL(url).searchParams.get(parametro) === lenta ? tardia.manejar() : horarios(url)),
    });
    abrir();
    await palabra("Servicio");
    if (cual === "profesional") await elegirEnHoja("Profesional", "Mateo Ruiz");
    else await elegirEnHoja("Servicio", /^Color/);
    const esperada = cual === "profesional" ? "11:00" : "10:00";
    await horaElegida(esperada);
    await tardia.soltar({ cuerpo: huecosDePrueba(["2026-12-18T13:00:00-03:00"]) });
    await asentar();
    expect(await horaElegida(esperada)).toBeInTheDocument();
    expect(screen.queryByText("13:00")).not.toBeInTheDocument();
  });

  it("un error tardío del profesional anterior no pisa los horarios del nuevo", async () => {
    const lucia = retenida();
    instalarBackend({
      [RUTA_NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
      [RUTA_HUECOS]: (url) => (new URL(url).searchParams.get("profesional_id") === IDS.lucia ? lucia.manejar() : horarios(url)),
    });
    abrir();
    await elegirEnHoja("Profesional", "Mateo Ruiz");
    await horaElegida("11:00");
    await lucia.soltar(errorDePrueba(500, "error_interno"));
    await asentar();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(await horaElegida("11:00")).toBeInTheDocument();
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
      await elegirEnHoja("Servicio", /^Color/);
      await horaElegida("10:00");
      await verTodos();
      expect(consultas(backend.llamadas).map((c) => [c.get("desde"), c.get("hasta")])).toContainEqual(["2026-12-17", "2027-01-16"]);
      const antes = consultas(backend.llamadas).length;
      const dias = () => within(screen.getByRole("group", { name: "Día" })).getAllByRole("radio");
      expect(dias()[0]).toHaveAccessibleName("jueves 17 de diciembre, sin horarios");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(32_000);
      });
      await waitFor(() => expect(consultas(backend.llamadas)).toHaveLength(antes + 1));
      expect(consultas(backend.llamadas).at(-1)?.get("desde")).toBe("2026-12-18");
      expect(consultas(backend.llamadas).at(-1)?.get("hasta")).toBe("2027-01-17");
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
      [RUTA_NEGOCIO]: [{ cuerpo: negocioDePrueba() }],
      [RUTA_HUECOS]: (url) =>
        ++n === 1 ? errorDePrueba(422, "fecha_fuera_de_rango") : huecosPorProfesional({ [IDS.lucia]: ["2026-12-18T10:00:00-03:00"] })(url),
    });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent("fechas ya no se pueden consultar");
    vi.setSystemTime(new Date("2026-12-18T00:10:00-03:00"));
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await horaElegida("10:00");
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
