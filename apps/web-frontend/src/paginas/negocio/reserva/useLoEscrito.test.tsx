import { act, renderHook } from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, it, vi } from "vitest";
import { DATOS_VACIOS } from "./datos";
import { AlmacenDeIntento } from "./intento";
import { useDuenoDeLoEscrito, useLoEscrito } from "./useLoEscrito";
import type { Sesion } from "./useSesionDelNegocio";

const ANA = "ana@ejemplo.com";
const BETO = "beto@ejemplo.com";
const DE_ANA = { nombre: "Ana Pérez", telefono: "11 5550-0101", email: ANA, aceptaPolitica: true };

const SIN_SESION: Sesion = { autenticada: false };
const de = (email: string): Sesion => ({
  autenticada: true,
  email: null,
  datos: { nombre: "x", telefono: null, email, canales: [], politica: null, lista_espera: [] },
});
/** Con sesión, pero la ficha no se pudo leer. */
const sinDatos = (): Sesion => ({ autenticada: true, email: "a***@ejemplo.com", datos: null });
/** Con sesión y ficha, pero sin email. */
const sinEmail = (): Sesion => de("");

function montar() {
  const intento = new AlmacenDeIntento();
  const olvidar = vi.spyOn(intento, "olvidar");
  const hook = renderHook(
    ({ sesion }: { sesion: Sesion }) => {
      const lo = useLoEscrito(intento);
      useDuenoDeLoEscrito(lo, sesion);
      return lo;
    },
    { initialProps: { sesion: null as Sesion }, wrapper: StrictMode },
  );
  const pasar = (...sesiones: Sesion[]) => sesiones.forEach((sesion) => hook.rerender({ sesion }));
  const escribir = (datos = DE_ANA) => act(() => hook.result.current.setDatos(datos));
  return { intento, olvidar, pasar, escribir, lo: () => hook.result.current };
}

/** Ana ingresada, con lo suyo escrito y un intento de reserva en curso. */
function ana() {
  const m = montar();
  m.pasar(de(ANA));
  m.escribir();
  const clave = m.intento.para("pedido");
  return { ...m, clave };
}

describe("con sesión pero sin poder saber el email", () => {
  it.each([
    ["datos sin leer", sinDatos],
    ["ficha sin email", sinEmail],
  ])("%s: conserva lo escrito, el intento y su clave", (_, sesion) => {
    const m = ana();
    m.pasar(sesion());
    expect(m.lo().datos).toEqual(DE_ANA);
    expect(m.intento.para("pedido")).toBe(m.clave);
    expect(m.olvidar).not.toHaveBeenCalled();
  });

  it("después se sabe que es el mismo email: se conserva", () => {
    const m = ana();
    m.pasar(sinDatos(), de(ANA));
    expect(m.lo().datos).toEqual(DE_ANA);
    expect(m.intento.para("pedido")).toBe(m.clave);
  });

  it("después se sabe que es otro email: se borra todo, aunque en el medio no se haya sabido", () => {
    const m = ana();
    m.pasar(sinDatos(), sinEmail(), de(BETO));
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.intento.para("pedido")).not.toBe(m.clave);
  });

  it("vence sin haberse sabido otro email: queda apartado de quien se conocía, fuera de la pantalla", () => {
    const m = ana();
    m.pasar(sinDatos(), SIN_SESION);
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.lo().emailApartado).toBe(ANA);
    m.pasar(de(BETO));
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.lo().emailApartado).toBeNull();
    expect(m.intento.para("pedido")).not.toBe(m.clave);
  });

  it("vence sin haberse sabido nunca el email: se borra", () => {
    const m = montar();
    m.pasar(sinDatos());
    m.escribir();
    const clave = m.intento.para("pedido");
    m.pasar(SIN_SESION);
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.lo().emailApartado).toBeNull();
    expect(m.intento.para("pedido")).not.toBe(clave);
  });

  it("nunca se supo y después se sabe cuál es, sin que venciera: es la misma sesión y se conserva", () => {
    const m = montar();
    m.escribir();
    const clave = m.intento.para("pedido");
    m.pasar(sinDatos(), de(ANA));
    expect(m.lo().datos).toEqual(DE_ANA);
    expect(m.intento.para("pedido")).toBe(clave);
  });
});

describe("con algo apartado y una sesión de la que no se sabe el email", () => {
  function apartadoDeAna() {
    const m = ana();
    m.pasar(SIN_SESION, sinDatos());
    return m;
  }

  it("lo apartado no se muestra ni se pierde", () => {
    const m = apartadoDeAna();
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.lo().emailApartado).toBe(ANA);
    expect(m.intento.para("pedido")).toBe(m.clave);
  });

  it("si era la misma persona, vuelve con su clave y con lo que haya cambiado", () => {
    const m = apartadoDeAna();
    m.escribir({ ...DATOS_VACIOS, telefono: "11 5550-0909" });
    m.pasar(de(ANA));
    expect(m.lo().datos).toEqual({ ...DE_ANA, telefono: "11 5550-0909" });
    expect(m.lo().emailApartado).toBeNull();
    expect(m.intento.para("pedido")).toBe(m.clave);
  });

  it("si es otra persona, lo apartado se borra y queda solo lo que escribió ella", () => {
    const m = apartadoDeAna();
    const suyo = { ...DATOS_VACIOS, nombre: "Beto Gómez" };
    m.escribir(suyo);
    m.pasar(de(BETO));
    expect(m.lo().datos).toEqual(suyo);
    expect(m.lo().emailApartado).toBeNull();
  });

  it("si esa sesión vence, se borra lo que se escribió en ella y lo apartado sigue esperando a su dueño", () => {
    const m = apartadoDeAna();
    m.escribir({ ...DATOS_VACIOS, nombre: "Alguien" });
    m.pasar(SIN_SESION);
    expect(m.lo().datos).toEqual(DATOS_VACIOS);
    expect(m.lo().emailApartado).toBe(ANA);
    m.pasar(de(ANA));
    expect(m.lo().datos).toEqual(DE_ANA);
  });
});

describe("el intento se olvida en el momento, no cuando React vuelve a dibujar", () => {
  it("la clave que se pide justo después de ingresar otra persona se conserva", () => {
    const m = ana();
    let nueva = "";
    act(() => {
      m.lo().setDatos(DE_ANA);
      m.lo().ingreso(BETO);
      nueva = m.intento.para("pedido");
    });
    expect(nueva).not.toBe(m.clave);
    expect(m.intento.para("pedido")).toBe(nueva);
  });
});
