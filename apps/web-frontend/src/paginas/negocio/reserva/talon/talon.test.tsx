import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { calculado, CELULAR, escribirHoja, fijarAncho } from "../../../../test/estilos";
import { Sello } from "../../../../compartido/ui/Sello";
import { Talon as TalonBase } from "../../../../compartido/ui/Talon";
import { TalonDelEnlace } from "../../enlace/TalonDelEnlace";
import { Hoja } from "./Hoja";
import { Talon } from "./Talon";

const css = (ruta: string) => readFileSync(join(import.meta.dirname, ruta), "utf8").replace(/\r/g, "");

describe("Talon y Sello", () => {
  it("muestra hora, fecha y detalle dentro de un artículo con nombre, y el sello se anuncia", () => {
    render(<Talon hora="10:00" fecha="viernes 18 de diciembre" detalle="Color con Lucía" sello={<Sello texto="AGENDADO" variante="agendado" anuncia={false} />} />);
    const talon = screen.getByRole("article", { name: "Tu turno" });
    expect(talon).toHaveTextContent("10:00");
    expect(talon).toHaveTextContent("viernes 18 de diciembre");
    expect(talon).toHaveTextContent("Color con Lucía");
    expect(screen.getByRole("status")).toHaveTextContent("AGENDADO");
  });
});

describe("Hoja", () => {
  function Pantalla() {
    const [abierta, setAbierta] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setAbierta(true)}>
          Abrir
        </button>
        {abierta && (
          <Hoja titulo="¿A qué hora?" alCerrar={() => setAbierta(false)}>
            <button type="button">10:00</button>
          </Hoja>
        )}
      </>
    );
  }

  it("es un diálogo con título que atrapa el foco y al cerrar lo devuelve", async () => {
    render(<Pantalla />);
    const abrir = screen.getByRole("button", { name: "Abrir" });
    await userEvent.click(abrir);
    expect(screen.getByRole("dialog", { name: "¿A qué hora?" })).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Cerrar" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "10:00" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(abrir).toHaveFocus();
  });

  it("se cierra con 'Cerrar' y tocando el velo, no tocando adentro", async () => {
    render(<Pantalla />);
    await userEvent.click(screen.getByRole("button", { name: "Abrir" }));
    await userEvent.click(screen.getByRole("button", { name: "10:00" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.click(document.querySelector(".cliente-velo")!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Abrir" }));
    await userEvent.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("Hoja: lo ya elegido", () => {
  it.each([
    ["un botón apretado", <button key="b" type="button" aria-pressed="true">11:00</button>, "button"],
    ["una casilla marcada", <input key="i" type="radio" aria-label="11:00" defaultChecked />, "radio"],
  ])("al abrir, el foco va a %s y no a la hoja", (_n, elegida, rol) => {
    render(
      <Hoja titulo="¿A qué hora?" alCerrar={() => {}}>
        <button type="button">10:00</button>
        {elegida}
      </Hoja>,
    );
    expect(screen.getByRole(rol, { name: "11:00" })).toHaveFocus();
  });
});

describe("Hoja: lo enfocado desaparece", () => {
  // En la app la hoja se vuelve a dibujar cuando cambia lo que muestra: el estado es de quien la usa.
  function Padre() {
    const [hay, setHay] = useState(true);
    return (
      <Hoja titulo="¿Qué día?" alCerrar={() => {}}>
        {hay && (
          <button type="button" onClick={() => setHay(false)}>
            Reintentar
          </button>
        )}
      </Hoja>
    );
  }

  it("el foco queda en la hoja y no en el body", async () => {
    render(<Padre />);
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(screen.getByRole("dialog")).toHaveFocus();
  });
});

describe("talón y sello del cliente: medidas", () => {
  const BASE = "../../../../compartido/ui/componentes.css";
  // Cada talón dice dónde va su sello y cuánto baja la hora; el sello es uno solo.
  const HOJAS = [
    ["la reserva", "talon.css", ".cliente-talon-sellos", BASE, ".cliente-talon-sellado .cliente-talon-hora"],
    ["el enlace", "../../enlace/enlace.css", ".ui-sello-agendado", BASE, ".enlace-talon-sellado .enlace-talon-hora"],
  ] as const;

  /** Las reglas de `selector`, fuera (`ancho` nulo) o dentro de la media de ese ancho máximo. */
  function regla(hoja: string, selector: string, ancho: number | null = null) {
    const bloques = [...hoja.matchAll(/@media \(max-width: (\d+)px\) \{\n([\s\S]*?)\n\}/g)];
    const dentro = ancho === null ? bloques.reduce((resto, b) => resto.replace(b[0], ""), hoja) : bloques.filter((b) => Number(b[1]) === ancho).map((b) => b[2]!.replace(/^ {2}/gm, "")).join("\n");
    const escapado = selector.replace(/[.+]/g, "\\$&");
    return [...dentro.matchAll(new RegExp(`(?:^|\\n)${escapado} \\{([^}]*)\\}`, "g"))].map((m) => m[1]).join("");
  }

  it.each(HOJAS)("%s: sello grande adentro, y la hora con 40 px arriba", (_n, ruta, caja, rutaDeCaja, hora) => {
    const sello = regla(css(BASE), ".ui-sello-agendado");
    expect(sello).toMatch(/font-size: 28px;/);
    expect(sello).toMatch(/border-width: 5px;/);
    expect(sello).toMatch(/border-radius: 12px;/);
    const lugar = regla(css(caja === ".ui-sello-agendado" ? rutaDeCaja : ruta), caja);
    expect(lugar).toMatch(/top: 20px;/);
    expect(lugar).toMatch(/right: 16px;/);
    expect(regla(css(ruta), hora)).toMatch(/margin-top: 40px;/);
  });

  it.each(HOJAS)("%s: bajo 360 px, sello chico debajo de 'Tu turno' y hora de 64 px", (_n, ruta, caja, rutaDeCaja, hora) => {
    const sello = regla(css(BASE), ".ui-sello-agendado", 359);
    expect(sello).toMatch(/font-size: 22px;/);
    expect(sello).toMatch(/border-width: 4px;/);
    expect(sello).toMatch(/border-radius: var\(--sello-radio-angosto\);/);
    const lugar = regla(css(caja === ".ui-sello-agendado" ? rutaDeCaja : ruta), caja, 359);
    expect(lugar).toMatch(/top: 46px;/);
    expect(lugar).toMatch(/right: 12px;/);
    expect(regla(css(ruta), hora, 359)).toMatch(/margin-top: 76px;/);
    expect(css(ruta)).toMatch(/font-size: 64px;/);
  });

  it("el enlace: hasta 389 px, el sello de una palabra larga baja y la hora le deja lugar", () => {
    const hoja = css("../../enlace/enlace.css");
    expect(regla(hoja, ".enlace-talon-sello-largo .ui-sello", 389)).toMatch(/top: 46px;/);
    expect(regla(hoja, ".enlace-talon-sello-largo .enlace-talon-hora", 389)).toMatch(/margin-top: 76px;/);
  });

  it.each([
    ["CONFIRMADO", true],
    ["CANCELADO", true],
    ["AGENDADO", false],
    ["EN ESPERA", false],
  ] as const)("el enlace: con el sello %s, palabra larga: %s", (sello, largo) => {
    render(<TalonDelEnlace inicio="2026-12-30T18:00:00Z" fin="2026-12-30T18:30:00Z" zona="America/Argentina/Buenos_Aires" sello={sello} />);
    const talon = screen.getByRole("article", { name: "Tu turno" });
    if (largo) expect(talon).toHaveClass("enlace-talon-sello-largo");
    else expect(talon).not.toHaveClass("enlace-talon-sello-largo");
  });

  it.each([
    ["el enlace", "../../enlace/enlace.css", ".enlace-talon .ui-talon-cuerpo", ".ui-talon.enlace-talon .ui-talon-pie", "../../enlace/TalonDelEnlace.tsx"],
    ["la tarjeta de Mis turnos", "../../../misTurnos/misTurnos.css", ".turno .ui-talon-cuerpo", ".ui-talon.turno .ui-talon-pie", "../../../misTurnos/TarjetaDeTurno.tsx"],
    ["la hoja de Mis turnos", "../../../misTurnos/misTurnos.css", ".turno-talon .ui-talon-cuerpo", ".ui-talon.turno-talon .ui-talon-pie", "../../../misTurnos/HojaDeTurno.tsx"],
  ])("%s: muescas de 22 px, radio 20 y relleno 20 y 14 × 20", (_n, ruta, cuerpo, pie, componente) => {
    expect(regla(css(ruta), cuerpo)).toMatch(/padding: 20px;/);
    expect(regla(css(ruta), pie)).toMatch(/--ui-muesca: 22px;/);
    expect(regla(css(ruta), pie)).toMatch(/padding: 14px 20px;/);
    // El radio es el de la variante "tarea"; la de "detalle" es de 24.
    expect(css(componente)).toContain('variante="tarea"');
    expect(css("../../../../compartido/ui/tokens.css")).toMatch(/--r-talon: 20px;/);
  });

  it("relleno 20 y 14 × 20, sin código de barras y con el logo de 32 px bajo 360", () => {
    expect(regla(css("../../enlace/enlace.css"), ".enlace-talon .ui-talon-cuerpo")).toMatch(/padding: 20px;/);
    expect(regla(css("../../enlace/enlace.css"), ".ui-talon.enlace-talon .ui-talon-pie")).toMatch(/padding: 14px 20px;/);
    expect(regla(css("../../../../compartido/negocio/negocio.css"), ".logo", 359)).toMatch(/width: 32px;\s+height: 32px;/);
    const { container } = render(<Talon hora="10:00" detalle="Corte" />);
    // El talón de la reserva es el compartido: sus medidas salen de ahí.
    expect(screen.getByRole("article")).toHaveClass("ui-talon", "ui-talon-tarea", "cliente-talon");
    expect(container.querySelector(".ui-talon-pie")).toHaveTextContent("Corte");
    expect(css("talon.css")).not.toMatch(/padding: (20px|14px 20px);/);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("el talón y el sello de los componentes base usan las mismas medidas, en píxeles", () => {
    const hoja = css("../../../../compartido/ui/componentes.css");
    expect(regla(hoja, ".ui-talon-cuerpo")).toMatch(/padding: 20px;/);
    expect(regla(hoja, ".ui-talon-pie")).toMatch(/padding: 14px 20px;/);
    expect(regla(hoja, ".ui-talon-pie")).toMatch(/border-top: 2px dashed var\(--tinta\);/);
    expect(regla(hoja, ".ui-talon-tarea .ui-talon-pie")).toMatch(/--ui-muesca: 22px;/);
    expect(regla(hoja, ".ui-sello-agendado")).toMatch(/top: 20px;\s+right: 16px;\s+border-width: 5px;\s+border-radius: 12px;\s+font-size: 28px;/);
    expect(regla(hoja, ".ui-sello-hecho")).toMatch(/top: var\(--sello-hecho-arriba\);[\s\S]*font-size: 22px;/);
    expect(regla(hoja, ".ui-sello")).toMatch(/border: 4px solid.*[\s\S]*border-radius: 10px;/);
    render(<TalonBase>10:00</TalonBase>);
    expect(screen.getByRole("article")).toHaveClass("ui-talon-tarea");
  });

  it("el talón del detalle de la Agenda: radio 24 y muescas de 26; el sello va girado -10°", () => {
    const hoja = css("../../../../compartido/ui/componentes.css");
    expect(regla(hoja, ".ui-talon-detalle")).toMatch(/border-radius: var\(--r-talon-detalle\);/);
    expect(css("../../../../compartido/ui/tokens.css")).toMatch(/--r-talon-detalle: 24px;/);
    expect(regla(hoja, ".ui-talon-pie")).toMatch(/--ui-muesca: 26px;/);
    expect(regla(hoja, ".ui-sello")).toMatch(/transform: rotate\(-10deg\);/);
  });

  it.each([
    ["../../../../compartido/ui/componentes.css", ".ui-hoja"],
    ["hoja.css", ".cliente-hoja"],
  ])("la hoja de %s mide como mucho 88vh y se desplaza por dentro", (ruta, selector) => {
    const reglas = regla(css(ruta), selector);
    expect(reglas).toMatch(/max-height: 88vh;/);
    expect(reglas).toMatch(/overflow-y: auto;/);
  });

  // El talón es el compartido: estos ajustes son los que dejan el de la reserva como se ve.
  it.each([
    ["el pie no es una grilla (no separa los renglones del detalle)", ".cliente-talon .ui-talon-pie", /display: block;/],
    ["las muescas toman el color del fondo de la página", ".cliente-talon", /--ui-talon-detras: var\(--talon-muesca, var\(--ui-fondo\)\);/],
    ["el sello se ubica con su zona, no por su cuenta", ".cliente-talon-sellos .ui-sello", /position: static;/],
    ["el talón sale pegado a la ranura", ".cliente-ranura + .cliente-talon", /margin-top: -5px;/],
  ])("la reserva: %s", (_n, selector, esperado) => {
    expect(regla(css("talon.css"), selector)).toMatch(esperado);
  });

  // Lo mismo, medido: con las hojas en el orden de la app, que gane el ajuste y no la regla del talón compartido.
  it("la reserva, ya aplicadas las hojas, en un celular y bajo 360 px", () => {
    const hoja = document.head.appendChild(document.createElement("style"));
    escribirHoja(hoja, ["../../../../compartido/ui/tokens.css", "../../../../compartido/ui/componentes.css", "talon.css"].map(css).join("\n"));
    try {
      const { container } = render(<Talon ranura hora="10:00" detalle="Corte" sello={<Sello texto="AGENDADO" variante="agendado" anuncia={false} />} />);
      const de = (selector: string, propiedad: string) => calculado(container.querySelector(selector)!, propiedad);
      expect(de(".ui-talon-pie", "display")).toBe("block");
      expect(de(".ui-talon-pie", "padding-top")).toBe("14px");
      expect(de("article", "margin-top")).toBe("-5px");
      expect(de(".ui-sello", "position")).toBe("static");
      expect(de(".ui-sello", "font-size")).toBe("28px");
      expect(de(".cliente-talon-hora", "margin-top")).toBe("40px");
      fijarAncho(359);
      expect(de(".ui-sello", "font-size")).toBe("22px");
      expect(de(".cliente-talon-sellos", "top")).toBe("46px");
      expect(de(".cliente-talon-hora", "margin-top")).toBe("76px");
    } finally {
      fijarAncho(CELULAR);
      hoja.remove();
    }
  });

  it("con sello el talón baja la hora; sin sello, no", () => {
    const { container, rerender } = render(<Talon hora="10:00" sello={null} />);
    expect(container.querySelector(".cliente-talon-sellado")).toBeNull();
    rerender(<Talon hora="10:00" sello={<Sello texto="AGENDADO" variante="agendado" anuncia={false} />} />);
    expect(container.querySelector(".cliente-talon-sellado")).not.toBeNull();
  });
});
