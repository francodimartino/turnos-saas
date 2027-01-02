import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Esquemas } from "../api/tipos";
import { asentar, errorDePrueba, huecosDePrueba, instalarBackend, negocioConEquipo, retenida, type RespuestaFalsa } from "../test/falsoBackend";

/** Al cambiar la persona (sesión vencida, "Salir" o un ingreso con otro email) no queda nada de la anterior. */

const SLUG = "barberia-del-centro";
const NEGOCIO = `GET /negocios/${SLUG}`;
const MIS_TURNOS = `GET /negocios/${SLUG}/mis-turnos`;
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const INICIAR = `POST /negocios/${SLUG}/sesion`;
const REAUTENTICAR = `POST /negocios/${SLUG}/sesion/reautenticar`;
const VER = `GET /negocios/${SLUG}/mis-datos`;
const EDITAR = `PATCH /negocios/${SLUG}/mis-datos`;
const BORRAR = `DELETE /negocios/${SLUG}/mis-datos`;
const PEDIR_EMAIL = `POST /negocios/${SLUG}/mis-datos/email/codigos`;
const CAMBIAR_EMAIL = `POST /negocios/${SLUG}/mis-datos/email`;

const ID = "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6";
const CANCELAR = `POST /negocios/${SLUG}/reservas/${ID}/cancelar`;
const MOVER = `POST /negocios/${SLUG}/reservas/${ID}/mover`;
const HUECOS = `GET /negocios/${SLUG}/reservas/${ID}/huecos`;

const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 100 } };
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));
const FALLA = errorDePrueba(500, "error_interno");

type Rutas = Parameters<typeof instalarBackend>[0];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-17T15:00:00-03:00") });
});

afterEach(() => {
  vi.useRealTimers();
});

function abrir(pantalla: "mis-turnos" | "mis-datos", rutas: Rutas) {
  const b = instalarBackend({ [NEGOCIO]: [{ cuerpo: negocioConEquipo() }], [CODIGOS]: () => ENVIADO, [INICIAR]: () => SESION, ...rutas });
  render(
    <MemoryRouter initialEntries={[`/${SLUG}/${pantalla}`]}>
      <App />
    </MemoryRouter>,
  );
  return b;
}

const tocar = (nombre: string) => userEvent.click(screen.getByRole("button", { name: nombre }));
const enLaHoja = (nombre: string) => userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: nombre }));

async function entrar(email: string) {
  await userEvent.type(await screen.findByLabelText("Email"), email);
  await tocar("Mandame el código");
  await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
}

describe("Mis datos: cambio de persona", () => {
  const A = "ana@ejemplo.com";
  const B = "beto@ejemplo.com";
  const ficha = (nombre: string, email: string): RespuestaFalsa => ({
    cuerpo: { nombre, telefono: "+5493415551234", email, canales: [], politica: null, lista_espera: [] } satisfies Esquemas["MisDatosOut"],
  });
  const DE_ANA = ficha("Ana Gómez", A);
  const DE_BETO = ficha("Beto Ruiz", B);
  const nombre = () => screen.getByLabelText("Nombre");

  /** La primera lectura es la de Ana; las siguientes, las que se pasen. */
  function lecturas(...siguientes: (RespuestaFalsa | (() => Promise<RespuestaFalsa>))[]) {
    const cola = [() => Promise.resolve(DE_ANA), ...siguientes.map((s) => (typeof s === "function" ? s : () => Promise.resolve(s)))];
    let n = 0;
    return () => cola[Math.min(n++, cola.length - 1)]!();
  }

  async function escribirComoAna() {
    await screen.findByLabelText("Nombre");
    await userEvent.clear(nombre());
    await userEvent.type(nombre(), "Borrador de Ana");
  }

  /** Cada forma de que la sesión de Ana se pierda, con el borrador sin guardar. */
  const PERDIDAS: [string, Rutas, RespuestaFalsa[], () => Promise<void>][] = [
    ["al guardar", { [EDITAR]: [SIN_SESION] }, [], () => tocar("Guardar")],
    ["al releer un guardado sin respuesta", { [EDITAR]: CAIDA }, [SIN_SESION], () => tocar("Guardar")],
    [
      "al pedir el código del email nuevo",
      { [EDITAR]: [ficha("Borrador de Ana", A)], [PEDIR_EMAIL]: [SIN_SESION] },
      [],
      async () => {
        await userEvent.type(screen.getByLabelText("Email"), "x");
        await tocar("Guardar");
      },
    ],
    [
      "al confirmar el email nuevo",
      { [EDITAR]: [ficha("Borrador de Ana", A)], [PEDIR_EMAIL]: [ENVIADO], [CAMBIAR_EMAIL]: [SIN_SESION] },
      [],
      async () => {
        await userEvent.type(screen.getByLabelText("Email"), "x");
        await tocar("Guardar");
        await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
      },
    ],
    [
      "al borrar",
      { [BORRAR]: [SIN_SESION] },
      [],
      async () => {
        await tocar("Borrar mis datos");
        await tocar("Sí, borrar mis datos");
      },
    ],
    [
      "al verificar un borrado dudoso",
      { [BORRAR]: CAIDA },
      [SIN_SESION],
      async () => {
        await tocar("Borrar mis datos");
        await tocar("Sí, borrar mis datos");
        await userEvent.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
      },
    ],
  ];

  it.each(PERDIDAS)("vence la sesión %s y entra otro email: no ve nada de lo anterior, ni mientras carga ni si falla", async (_n, rutas, intermedias, perder) => {
    const carga = retenida();
    abrir("mis-datos", { [VER]: lecturas(...intermedias, () => carga.manejar(), DE_BETO), ...rutas });
    await escribirComoAna();
    await perder();
    await screen.findByRole("button", { name: "Mandame el código" });
    expect(screen.getByLabelText("Email")).toHaveValue("");
    await entrar(B);
    await carga.llego;
    expect(screen.getByText("Cargando tus datos…")).toBeInTheDocument();
    expect(document.body.innerHTML).not.toMatch(/Ana|Borrador de|Guardado|Guardamos|No pudimos/);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await carga.soltar(FALLA);
    await screen.findByRole("heading", { name: "Algo se trabó." });
    expect(document.body.innerHTML).not.toMatch(/Ana|Borrador de/);
    await tocar("Reintentar");
    await screen.findByLabelText("Nombre");
    expect(nombre()).toHaveValue("Beto Ruiz");
    expect(screen.getByLabelText("Email")).toHaveValue(B);
  });

  it("si vuelve a entrar la misma persona, lo escrito sigue y no se manda solo", async () => {
    const b = abrir("mis-datos", { [VER]: lecturas(DE_ANA), [EDITAR]: [SIN_SESION] });
    await escribirComoAna();
    await tocar("Guardar");
    await entrar("ANA@ejemplo.com");
    await screen.findByLabelText("Nombre");
    expect(nombre()).toHaveValue("Borrador de Ana");
    expect(b.cuantas(EDITAR)).toBe(1);
  });

  it("con el código vencido, si al verificar entra otro email, lo escrito se borra", async () => {
    abrir("mis-datos", { [VER]: lecturas(DE_BETO), [EDITAR]: [errorDePrueba(403, "requiere_codigo_reciente")], [REAUTENTICAR]: [SESION] });
    await escribirComoAna();
    await tocar("Guardar");
    await screen.findByText(/para guardar tus cambios/);
    await entrar(B);
    await screen.findByLabelText("Nombre");
    expect(nombre()).toHaveValue("Beto Ruiz");
  });

  it("sin email en la ficha no se puede saber que es la misma persona: se borra", async () => {
    const sinEmail: RespuestaFalsa = { cuerpo: { ...(DE_ANA as { cuerpo: Esquemas["MisDatosOut"] }).cuerpo, email: null } };
    abrir("mis-datos", { [VER]: [sinEmail], [EDITAR]: [SIN_SESION] });
    await escribirComoAna();
    await tocar("Guardar");
    await entrar(A);
    await screen.findByLabelText("Nombre");
    expect(nombre()).toHaveValue("Ana Gómez");
  });

  it("si al reverificar la sesión ya no existe, queda el ingreso en cero", async () => {
    abrir("mis-datos", { [VER]: lecturas(DE_BETO), [EDITAR]: [errorDePrueba(403, "requiere_codigo_reciente")], [REAUTENTICAR]: [SIN_SESION] });
    await escribirComoAna();
    await tocar("Guardar");
    await screen.findByText(/para guardar tus cambios/);
    await entrar(A);
    await screen.findByText("Tu sesión venció. Ingresá de nuevo con tu email.");
    expect(screen.getByLabelText("Email")).toHaveValue("");
    expect(screen.queryByLabelText("Código de 6 números")).not.toBeInTheDocument();
    await entrar(B);
    await screen.findByLabelText("Nombre");
    expect(nombre()).toHaveValue("Beto Ruiz");
  });

  it("un guardado de la anterior que contesta tarde no pisa a quien entró después", async () => {
    const guardado = retenida();
    abrir("mis-datos", { [VER]: lecturas(DE_BETO), [EDITAR]: guardado.manejar, [BORRAR]: [SIN_SESION] });
    await escribirComoAna();
    await tocar("Guardar");
    await guardado.llego;
    await tocar("Borrar mis datos");
    await tocar("Sí, borrar mis datos");
    await entrar(B);
    await screen.findByLabelText("Nombre");
    await guardado.soltar(ficha("Borrador de Ana", A));
    await asentar();
    expect(nombre()).toHaveValue("Beto Ruiz");
    expect(document.body.innerHTML).not.toMatch(/Borrador de|Guardado/);
  });
});

describe("Mis turnos: cambio de persona", () => {
  const turno = (id: string, servicio: string, inicio: string): Esquemas["TurnoPropioOut"] => ({
    id,
    codigo: "K7M4",
    servicio,
    profesional: "Lucía",
    inicio,
    fin: inicio,
    estado: "confirmed",
    inicio_propuesto: null,
    fin_propuesto: null,
    cambio_vence_en: null, atendia_antes: null, profesional_atiende: true, resultado_cambio: null,
  });
  const lista = (...turnos: Esquemas["TurnoPropioOut"][]): RespuestaFalsa => ({ cuerpo: { turnos, cancelados: [] } });
  const DE_ANA = lista(turno(ID, "Color de Ana", "2027-03-01T11:00:00-03:00"));
  const DE_BETO = lista(turno("d5e6f708-1b2c-4d3e-9f40-b2c3d4e5f607", "Corte de Beto", "2027-03-02T11:00:00-03:00"));
  const huecos = () => ({ cuerpo: huecosDePrueba(["2026-12-22T10:00:00-03:00"]) });

  function lecturas(...siguientes: (RespuestaFalsa | (() => Promise<RespuestaFalsa>))[]) {
    const cola = [() => Promise.resolve(DE_ANA), ...siguientes.map((s) => (typeof s === "function" ? s : () => Promise.resolve(s)))];
    let n = 0;
    return () => cola[Math.min(n++, cola.length - 1)]!();
  }

  async function abrirHoja(accion: "Cancelar" | "Cambiar") {
    await userEvent.click(await screen.findByRole("button", { name: /^Ver talón de Color de Ana/ }));
    await enLaHoja(accion);
  }
  async function cancelar() {
    await abrirHoja("Cancelar");
    await enLaHoja("Sí, cancelar");
  }

  const PERDIDAS: [string, Rutas, RespuestaFalsa[], () => Promise<void>][] = [
    ["vence al cancelar", { [CANCELAR]: [SIN_SESION] }, [], cancelar],
    ["vence al releer una cancelación sin respuesta", { [CANCELAR]: CAIDA }, [SIN_SESION], cancelar],
    ["vence al recargar después de cancelar", { [CANCELAR]: [{ cuerpo: {} }] }, [SIN_SESION], cancelar],
    ["vence al pedir los horarios", { [HUECOS]: [SIN_SESION] }, [], () => abrirHoja("Cambiar")],
    [
      "vence al guardar el horario nuevo",
      { [HUECOS]: huecos, [MOVER]: [SIN_SESION] },
      [],
      async () => {
        await abrirHoja("Cambiar");
        await userEvent.click(await screen.findByRole("radio", { name: "10:00" }));
        await enLaHoja("Guardar cambio");
      },
    ],
    ["se cierra con Salir", { [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] }, [], async () => userEvent.click(await screen.findByRole("button", { name: "Salir" }))],
    [
      "se cierra con Salir después de un error y un aviso",
      { [CANCELAR]: [errorDePrueba(409, "turno_no_modificable")], [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] },
      [DE_ANA],
      async () => {
        await cancelar();
        await screen.findByRole("status");
        await userEvent.click(await screen.findByRole("button", { name: "Salir" }));
      },
    ],
  ];

  it.each(PERDIDAS)("la sesión %s y entra otra persona: no ve nada de la anterior, ni mientras carga ni si falla", async (_n, rutas, intermedias, perder) => {
    const carga = retenida();
    abrir("mis-turnos", { [MIS_TURNOS]: lecturas(...intermedias, () => carga.manejar(), DE_BETO), ...rutas });
    await perder();
    await screen.findByRole("button", { name: "Mandame el código" });
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveValue("");
    await entrar("beto@ejemplo.com");
    await carga.llego;
    expect(screen.getByText("Cargando tus turnos…")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Ana|Cancelaste|No pudimos|ya no se puede/);
    await carga.soltar(FALLA);
    await screen.findByRole("heading", { name: "Algo se trabó." });
    expect(document.body.textContent).not.toMatch(/Ana|Cancelaste|ya no se puede/);
    await tocar("Reintentar");
    await screen.findByRole("article", { name: "Corte de Beto" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["Salir", { [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] } as Rutas, async () => userEvent.click(await screen.findByRole("button", { name: "Salir" }))],
    ["la sesión vencida", { [HUECOS]: [SIN_SESION, huecos()] } as Rutas, () => abrirHoja("Cambiar")],
  ])("una lista pedida antes de %s que llega tarde no vuelve a mostrar los turnos", async (_n, rutas, perder) => {
    const recarga = retenida();
    const MARCA = errorDePrueba(409, "cambio_ya_pendiente");
    abrir("mis-turnos", { [MIS_TURNOS]: lecturas(() => recarga.manejar()), [CANCELAR]: [MARCA], ...rutas });
    await cancelar();
    await recarga.llego;
    await perder();
    await screen.findByRole("button", { name: "Mandame el código" });
    await recarga.soltar(DE_ANA);
    await asentar();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
  });
});

describe("la carga: bloques color línea, recién a los 300 ms y anunciada", () => {
  const css = (ruta: string) => readFileSync(join(import.meta.dirname, "..", ruta), "utf8");

  it.each([
    ["compartido/negocio/negocio.css", ".negocio-cargando"],
    ["paginas/misTurnos/misTurnos.css", ".mis-turnos-cargando"],
    ["paginas/misDatos/misDatos.css", ".mis-datos-cargando"],
    ["paginas/negocio/enlace/enlace.css", ".enlace-cargando"],
  ])("%s: `%s` aparece a los 300 ms", (ruta, clase) => {
    expect(css(ruta)).toMatch(new RegExp(`\\${clase} \\{[^}]*animation: [a-z-]+ 0s linear 0\\.3s backwards;`));
  });

  it.each(["compartido/negocio/negocio.css", "paginas/misTurnos/misTurnos.css", "paginas/misDatos/misDatos.css", "paginas/negocio/enlace/enlace.css"])(
    "%s pinta sus bloques de color línea",
    (ruta) => {
      expect(css(ruta)).toMatch(/\.esqueleto \{[^}]*background: var\(--linea\);/);
    },
  );

  it("la del negocio se anuncia como ocupada", async () => {
    const carga = retenida();
    instalarBackend({ [NEGOCIO]: carga.manejar });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}/mis-turnos`]}>
        <App />
      </MemoryRouter>,
    );
    expect((await screen.findByText("Cargando…")).parentElement).toHaveAttribute("aria-busy", "true");
  });
});
