import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ErrorApi } from "../api/cliente";
import { retenida } from "../test/falsoBackend";
import { NoSabemosSiSeGuardo, SEGUIMOS_SIN_CONEXION, TEXTO_SIN_SABER, TITULO_SIN_SABER } from "./NoSabemosSiSeGuardo";

function montar(alVer: () => Promise<unknown>) {
  const alVisto = vi.fn();
  const u = userEvent.setup();
  const vista = render(<NoSabemosSiSeGuardo alVer={alVer} alVisto={alVisto} />);
  return { u, alVisto, ...vista };
}

const hoja = () => screen.getByRole("alertdialog", { name: TITULO_SIN_SABER });
const boton = () => screen.getByRole("button", { name: "Ver cómo quedó" });

describe("no sabemos si se guardó", () => {
  it("explica qué pasó y ofrece un solo botón, con el foco: mirar, nunca repetir", () => {
    montar(() => Promise.resolve());
    expect(hoja()).toHaveAccessibleDescription(TEXTO_SIN_SABER);
    expect(screen.getAllByRole("button")).toEqual([boton()]);
    expect(boton()).toHaveFocus();
  });

  it("mientras mira queda cargando: ni el doble click ni Escape hacen otra cosa, y el foco no se va al body", async () => {
    const espera = retenida();
    const alVer = vi.fn(espera.manejador);
    const { u, alVisto } = montar(alVer);
    await u.dblClick(boton());
    await u.keyboard("{Escape}");
    await u.keyboard("{Tab}");
    expect(alVer).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Cargando…" })).toBeDisabled();
    expect(hoja()).toHaveFocus();
    expect(alVisto).not.toHaveBeenCalled();
    await espera.responder({});
    expect(alVisto).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["sin red", new TypeError("sin red")],
    ["falla del servidor", new ErrorApi(503, "x", "m")],
  ])("%s al mirar: avisa que sigue sin saber y deja volver a intentar", async (_caso, error) => {
    const alVer = vi.fn().mockRejectedValueOnce(error).mockResolvedValueOnce(undefined);
    const { u, alVisto } = montar(alVer);
    await u.click(boton());
    expect(await screen.findByRole("alert")).toHaveTextContent(SEGUIMOS_SIN_CONEXION);
    expect(alVisto).not.toHaveBeenCalled();
    expect(boton()).toHaveFocus();
    await u.click(boton());
    expect(alVisto).toHaveBeenCalledTimes(1);
  });

  it("un rechazo (sin permiso) ya dice cómo quedó: se da por visto", async () => {
    const { u, alVisto } = montar(() => Promise.reject(new ErrorApi(403, "permiso_denegado", "m")));
    await u.click(boton());
    expect(alVisto).toHaveBeenCalledTimes(1);
  });

  it("si la sacan de la pantalla mientras mira, no avisa que se vio", async () => {
    const espera = retenida();
    const { u, alVisto, unmount } = montar(espera.manejador);
    await u.click(boton());
    unmount();
    await espera.responder({});
    expect(alVisto).not.toHaveBeenCalled();
  });
});
