import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SelectorDeHorarios } from "./SelectorDeHorarios";
import type { EstadoDeHorarios, MasFechas } from "./tipos";

const ZONA = "America/Argentina/Buenos_Aires";
const SIN_NADA: MasFechas = { hayMas: true, cargando: false, error: null, ultimaFecha: null };

function estadoCon(mas: Partial<MasFechas> | undefined, horarios = [{ inicio: "2026-12-23T10:00:00-03:00", fin: "2026-12-23T10:30:00-03:00", profesionales: ["p"] }]): EstadoDeHorarios {
  return { tipo: "listo", horarios, hoy: "2026-12-22", dias: 31, aviso: null, ...(mas === undefined ? {} : { masFechas: { ...SIN_NADA, ...mas } }) };
}

function mostrar(estado: EstadoDeHorarios, onVerMas: (() => void) | undefined) {
  return render(<SelectorDeHorarios estado={estado} zonaHoraria={ZONA} elegido={null} onElegir={vi.fn()} onReintentar={vi.fn()} onVerMas={onVerMas} />);
}

describe("SelectorDeHorarios: ver más fechas", () => {
  it("ofrece el botón y lo llama con un clic", async () => {
    const onVerMas = vi.fn();
    mostrar(estadoCon({}), onVerMas);
    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(onVerMas).toHaveBeenCalledTimes(1);
  });

  it("mientras carga, el botón queda marcado como no disponible, sigue en el foco, anuncia la búsqueda y los clics no hacen nada", async () => {
    const onVerMas = vi.fn();
    mostrar(estadoCon({ cargando: true }), onVerMas);
    const boton = screen.getByRole("button", { name: "Ver más fechas" });
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Buscando más fechas…");
    await userEvent.click(boton);
    await userEvent.dblClick(boton);
    expect(onVerMas).not.toHaveBeenCalled();
  });

  it("si falló, muestra el error como alerta y sigue ofreciendo el botón", () => {
    mostrar(estadoCon({ error: "No hay conexión con el servidor." }), vi.fn());
    expect(screen.getByRole("alert")).toHaveTextContent("No hay conexión con el servidor.");
    expect(screen.getByRole("button", { name: "Ver más fechas" })).toBeInTheDocument();
  });

  it("al llegar al límite no hay botón: avisa el último día y lleva el foco al aviso", async () => {
    const { rerender } = mostrar(estadoCon({}), vi.fn());
    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    rerender(
      <SelectorDeHorarios
        estado={estadoCon({ hayMas: false, ultimaFecha: "2027-03-22" })}
        zonaHoraria={ZONA}
        elegido={null}
        onElegir={vi.fn()}
        onReintentar={vi.fn()}
        onVerMas={vi.fn()}
      />,
    );
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
    const fin = screen.getByRole("status");
    expect(fin).toHaveTextContent(/último día para reservar es el lunes 22 de marzo/);
    expect(fin).toHaveTextContent("hasta 90 días adelante");
    expect(fin).toHaveFocus();
  });

  it.each([
    ["2027-01-21", "hasta 30 días adelante"],
    ["2026-12-23", "hasta 1 día adelante"],
    ["2027-03-22", "hasta 90 días adelante"],
  ])("el aviso del límite con último día %s dice el plazo del negocio (%s)", (ultimaFecha, texto) => {
    mostrar(estadoCon({ hayMas: false, ultimaFecha }), vi.fn());
    expect(screen.getByRole("status")).toHaveTextContent(texto);
  });

  it("sin más fechas ni límite informado (horarios para mover un turno) no muestra nada de esto", () => {
    mostrar(estadoCon(undefined), vi.fn());
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("sin quien atienda el pedido (sin onVerMas) no se ofrece el botón", () => {
    mostrar(estadoCon({}), undefined);
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
  });

  it("sin horarios en la primera ventana igual ofrece ver más fechas, sin decir que vuelva más adelante", () => {
    mostrar(estadoCon({}, []), vi.fn());
    expect(screen.getByText("No hay horarios libres en los próximos 31 días.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver más fechas" })).toBeInTheDocument();
  });

  it("sin horarios y sin más fechas dice que vuelva a mirar más adelante", () => {
    mostrar(estadoCon({ hayMas: false, ultimaFecha: "2027-03-22" }, []), vi.fn());
    expect(screen.getByText(/Volvé a mirar más adelante/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
  });
});
