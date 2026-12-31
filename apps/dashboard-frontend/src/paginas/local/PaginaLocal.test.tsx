import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarConSesion, montarPantalla } from "../../test/montar";
import { PaginaLocal } from "./PaginaLocal";

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SETTINGS = {
  local_direccion: "Calle 1",
  local_horarios: "Lun a Vie 9 a 18",
  booking_approval_timeout_hours: 24,
  end_customer_extra_fields: ["obra_social"],
  otra_clave: { no: "se toca" },
};

function base(extra: Parameters<typeof instalarBackend>[0] = {}) {
  return instalarBackend({
    "GET /auth/sesion": [OWNER],
    "GET /local/settings": [{ cuerpo: { settings: SETTINGS } }],
    ...extra,
  });
}

/**
 * El formulario se pinta con los datos del local, que pueden llegar antes que la sesión: hasta saber el permiso está
 * deshabilitado y lo que se toque se pierde. En el panel no pasa (`RutaProtegida` espera la sesión).
 */
async function habilitado(buscado: Promise<HTMLElement>): Promise<HTMLElement> {
  const elemento = await buscado;
  await waitFor(() => expect(elemento).toBeEnabled());
  return elemento;
}

describe("PaginaLocal", () => {
  it("muestra los datos actuales del local", async () => {
    base();
    montarPantalla(<PaginaLocal />);
    expect(await screen.findByLabelText("Dirección")).toHaveValue("Calle 1");
    expect(screen.getByLabelText("Horarios de atención")).toHaveValue("Lun a Vie 9 a 18");
    expect(screen.getByLabelText("Contacto")).toHaveValue("");
    expect(screen.getByLabelText("Horas para aprobar un turno")).toHaveValue("24");
    expect(screen.getByLabelText("Identificador del dato 1")).toHaveValue("obra_social");
  });

  it("guarda solo lo que cambió, sin pisar otras claves", async () => {
    const backend = base({ "PATCH /local/settings": () => ({ cuerpo: { settings: SETTINGS } }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const direccion = await habilitado(screen.findByLabelText("Dirección"));
    await u.clear(direccion);
    await u.type(direccion, "Calle 2");
    await u.type(screen.getByLabelText("Contacto"), "11 5555 0000");
    const horas = screen.getByLabelText("Horas para aprobar un turno");
    await u.clear(horas);
    await u.type(horas, "48");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "PATCH /local/settings")?.cuerpo).toEqual({
      settings: { local_direccion: "Calle 2", local_contacto: "11 5555 0000", booking_approval_timeout_hours: 48 },
    });
  });

  it("vaciar un texto borra la clave (null) y se pueden editar los datos adicionales de clientes", async () => {
    const backend = base({ "PATCH /local/settings": () => ({ cuerpo: { settings: SETTINGS } }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    await u.clear(await habilitado(screen.findByLabelText("Horarios de atención")));
    await u.click(screen.getByRole("button", { name: "Agregar dato adicional" }));
    await u.type(screen.getByLabelText("Identificador del dato 2"), "alergias");
    await u.type(screen.getByLabelText("Nombre del dato 2"), "Alergias");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /local/settings")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "PATCH /local/settings")?.cuerpo).toEqual({
      settings: {
        local_horarios: null,
        end_customer_extra_fields: [
          { key: "obra_social", label: "obra_social" },
          { key: "alergias", label: "Alergias" },
        ],
      },
    });
  });

  it.each(["0", "169", "1000", "2.5", "abc"])("el timeout %s se rechaza en el cliente sin llamar al backend", async (valor) => {
    const backend = base({ "PATCH /local/settings": () => ({ cuerpo: { settings: SETTINGS } }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, valor);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(horas).toHaveAccessibleDescription(/entre 1 y 168|número entero/);
    expect(backend.cuantas("PATCH /local/settings")).toBe(0);
  });

  it.each(["1", "168"])("el timeout %s (límite) se acepta y se envía", async (valor) => {
    const backend = base({ "PATCH /local/settings": () => ({ cuerpo: { settings: SETTINGS } }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, valor);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "PATCH /local/settings")?.cuerpo).toEqual({
      settings: { booking_approval_timeout_hours: Number(valor) },
    });
  });

  it("un timeout fuera de 1-168 rechazado por el backend (422) se muestra junto al campo", async () => {
    base({
      "PATCH /local/settings": () => ({
        status: 422,
        cuerpo: { detail: { codigo: "valor_invalido", mensaje: "booking_approval_timeout_hours debe estar entre 1 y 168" } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, "500");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(horas).toHaveAccessibleDescription(/entre 1 y 168/));
  });

  it("un 422 parametros_invalidos se muestra como mensaje general, sin nombres de campos", async () => {
    base({
      "PATCH /local/settings": () => ({
        status: 422,
        cuerpo: { detail: { codigo: "parametros_invalidos", mensaje: "Los parámetros del pedido no son válidos." } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, "100");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
  });

  it("valida que las horas sean un entero y que los datos adicionales tengan identificador", async () => {
    const backend = base();
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, "dos");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(horas).toHaveAccessibleDescription(/número entero/);
    await u.clear(horas);
    await u.type(horas, "24");
    await u.click(screen.getByRole("button", { name: "Agregar dato adicional" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByText(/necesita un identificador/)).toBeInTheDocument();
    expect(backend.cuantas("PATCH /local/settings")).toBe(0);
  });

  it("sin cambios no llama al backend", async () => {
    const backend = base();
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    await u.click(await screen.findByRole("button", { name: "Guardar" }));
    expect(screen.getByText("No hay cambios para guardar")).toBeInTheDocument();
    expect(backend.cuantas("PATCH /local/settings")).toBe(0);
  });

  it("sin manage_schedule el formulario es de solo lectura y no tiene botón de guardar", async () => {
    base({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })] });
    montarConSesion(<PaginaLocal />);
    expect(await screen.findByLabelText("Dirección")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
  });

  it("un 403 del backend se informa como falta de permiso", async () => {
    base({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_schedule"] })],
      "PATCH /local/settings": () => ({ status: 403, cuerpo: { detail: { codigo: "permiso_denegado", mensaje: "no" } } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    await u.type(await habilitado(screen.findByLabelText("Contacto")), "x");
    await u.click(await screen.findByRole("button", { name: "Guardar" }));
    expect(await screen.findByText(/No tenés permiso/)).toBeInTheDocument();
  });

  describe("anticipación máxima de reserva", () => {
    const ETIQUETA = "Anticipación máxima de reserva (días)";
    const PATCH = "PATCH /local/settings";

    it("muestra el valor por defecto (90) al owner", async () => {
      base({ "GET /local/settings": [{ cuerpo: { settings: { ...SETTINGS, booking_max_advance_days: 90 } } }] });
      montarPantalla(<PaginaLocal />);
      expect(await screen.findByLabelText(ETIQUETA)).toHaveValue("90");
    });

    it.each(["1", "365"])("el borde %s se envía", async (valor) => {
      const backend = base({ [PATCH]: () => ({ cuerpo: { settings: SETTINGS } }) });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      await u.type(campo, valor);
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      expect(await screen.findByText("Guardado")).toBeInTheDocument();
      expect(backend.llamadas.find((l) => l.clave === PATCH)?.cuerpo).toEqual({ settings: { booking_max_advance_days: Number(valor) } });
    });

    it.each(["0", "366", "", "abc", "2.5"])("el valor %j bloquea el envío", async (valor) => {
      const backend = base({ [PATCH]: () => ({ cuerpo: { settings: SETTINGS } }) });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      if (valor !== "") await u.type(campo, valor);
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      expect(campo).toHaveAccessibleDescription(/entre 1 y 365/);
      expect(backend.cuantas(PATCH)).toBe(0);
    });

    it("muestra el error del servidor junto al campo", async () => {
      base({
        [PATCH]: () => ({
          status: 422,
          cuerpo: { detail: { codigo: "anticipacion_maxima_invalida", mensaje: "La anticipación debe ser de 1 a 365 días" } },
        }),
      });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      await u.type(campo, "30");
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      await waitFor(() => expect(campo).toHaveAccessibleDescription(/de 1 a 365 días/));
    });

    it("un valor guardado distinto del default se muestra y no se reenvía si no se toca", async () => {
      const backend = base({
        "GET /local/settings": [{ cuerpo: { settings: { ...SETTINGS, booking_max_advance_days: 45 } } }],
        [PATCH]: () => ({ cuerpo: { settings: SETTINGS } }),
      });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      expect(await screen.findByLabelText(ETIQUETA)).toHaveValue("45");
      await u.type(screen.getByLabelText("Contacto"), "x");
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      expect(await screen.findByText("Guardado")).toBeInTheDocument();
      expect(backend.llamadas.find((l) => l.clave === PATCH)?.cuerpo).toEqual({ settings: { local_contacto: "x" } });
    });

    it("si la respuesta no trae la clave, el campo muestra 90", async () => {
      base();
      montarPantalla(<PaginaLocal />);
      expect(await screen.findByLabelText(ETIQUETA)).toHaveValue("90");
    });

    it("un 503 al guardar sale como error general y conserva el valor escrito", async () => {
      base({ [PATCH]: () => ({ status: 503, cuerpo: { detail: { codigo: "servicio_no_disponible", mensaje: "Servicio no disponible, probá de nuevo" } } }) });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      await u.type(campo, "120");
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
      expect(campo).toHaveValue("120");
    });

    it("con la red caída al guardar sale un error general y conserva el valor escrito", async () => {
      base({
        [PATCH]: () => {
          throw new TypeError("Failed to fetch");
        },
      });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      await u.type(campo, "120");
      await u.click(screen.getByRole("button", { name: "Guardar" }));
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(campo).toHaveValue("120");
      expect(campo).not.toHaveAccessibleDescription(/Failed to fetch/);
    });

    it("mientras el guardado está en curso el botón y el campo quedan deshabilitados y un segundo clic no envía otro PATCH", async () => {
      let liberar: () => void = () => {};
      const demora = new Promise<void>((resolver) => {
        liberar = resolver;
      });
      const backend = base({
        [PATCH]: async () => {
          await demora;
          return { cuerpo: { settings: SETTINGS } };
        },
      });
      const u = userEvent.setup();
      montarPantalla(<PaginaLocal />);
      const campo = await habilitado(screen.findByLabelText(ETIQUETA));
      await u.clear(campo);
      await u.type(campo, "30");
      const boton = screen.getByRole("button", { name: "Guardar" });
      await u.click(boton);
      await waitFor(() => expect(boton).toBeDisabled());
      expect(campo).toBeDisabled();
      await u.click(boton);
      expect(backend.cuantas(PATCH)).toBe(1);
      liberar();
      expect(await screen.findByText("Guardado")).toBeInTheDocument();
      expect(backend.cuantas(PATCH)).toBe(1);
      expect(boton).toBeEnabled();
      expect(campo).toBeEnabled();
    });

    it("el staff que no es owner no ve ni edita el campo", async () => {
      base({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_schedule"] })] });
      montarConSesion(<PaginaLocal />);
      await screen.findByLabelText("Dirección");
      expect(screen.queryByLabelText(ETIQUETA)).not.toBeInTheDocument();
    });
  });
});

describe("modelo formulario", () => {
  const guardado = () => ({ cuerpo: { settings: { ...SETTINGS, local_direccion: "Calle 2" } } });

  async function escribir() {
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const direccion = await habilitado(screen.findByLabelText("Dirección"));
    await u.clear(direccion);
    await u.type(direccion, "Calle 2");
    return { u, direccion };
  }

  const pestanaPregunta = () => {
    const evento = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(evento);
    return evento.defaultPrevented;
  };

  it("hay cambios sin guardar desde que se escribe hasta que se guarda, y Guardado se va al volver a escribir", async () => {
    base({ "PATCH /local/settings": guardado });
    const { u, direccion } = await escribir();
    expect(pestanaPregunta()).toBe(true);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Guardado");
    // El aviso de salida se quita en un efecto, después de pintar "Guardado".
    await waitFor(() => expect(pestanaPregunta()).toBe(false));
    await u.type(direccion, "0");
    expect(screen.queryByText("Guardado")).not.toBeInTheDocument();
  });

  it("si falla la red lo dice, conserva lo escrito y sigue habiendo cambios", async () => {
    base({
      "PATCH /local/settings": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    const { u, direccion } = await escribir();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
    expect(direccion).toHaveValue("Calle 2");
    expect(pestanaPregunta()).toBe(true);
  });

  it("mientras guarda dice Guardando… y no deja repetir", async () => {
    let soltar: () => void = () => undefined;
    const compuerta = new Promise<void>((r) => (soltar = r));
    base({ "PATCH /local/settings": async () => (await compuerta, guardado()) });
    const { u, direccion } = await escribir();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(direccion).toBeDisabled();
    soltar();
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
  });

  it("el foco va al campo con error al enviar y no se mueve al seguir escribiendo en otro", async () => {
    base();
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const horas = await habilitado(screen.findByLabelText("Horas para aprobar un turno"));
    await u.clear(horas);
    await u.type(horas, "999");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(horas).toHaveFocus();
    expect(horas).toBeInvalid();
    const contacto = screen.getByLabelText("Contacto");
    await u.type(contacto, "abc");
    expect(contacto).toHaveFocus();
  });
});

describe("estados de Datos del local", () => {
  it("cargando: lo anuncia y todavía no muestra el formulario", () => {
    base({ "GET /local/settings": () => new Promise(() => undefined) });
    montarPantalla(<PaginaLocal />);
    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
  });

  it("vacío: sin nada cargado los campos quedan en blanco y no hay datos adicionales", async () => {
    base({ "GET /local/settings": [{ cuerpo: { settings: {} } }] });
    montarPantalla(<PaginaLocal />);
    expect(await screen.findByLabelText("Dirección")).toHaveValue("");
    expect(screen.getByLabelText("Horarios de atención")).toHaveValue("");
    expect(screen.getByLabelText("Contacto")).toHaveValue("");
    expect(screen.getByLabelText("Horas para aprobar un turno")).toHaveValue("");
    expect(screen.queryByLabelText(/Identificador del dato/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agregar dato adicional" })).toBeInTheDocument();
  });

  it("error: lo anuncia y Reintentar vuelve a pedir los datos", async () => {
    const backend = base({ "GET /local/settings": [{ status: 500 }, { cuerpo: { settings: SETTINGS } }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const reintentar = await screen.findByRole("button", { name: "Reintentar" });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    await u.click(reintentar);
    expect(await screen.findByLabelText("Dirección")).toHaveValue("Calle 1");
    expect(backend.cuantas("GET /local/settings")).toBe(2);
  });
});

describe("números, datos adicionales y foco", () => {
  it.each([
    ["Horas para aprobar un turno", "024", { booking_approval_timeout_hours: 24 }],
    ["Anticipación máxima de reserva (días)", "030", { booking_max_advance_days: 30 }],
  ])("en %s, escribir %s y guardar no deja cambios falsos", async (etiqueta, valor, respuesta) => {
    const settings = { ...SETTINGS, booking_approval_timeout_hours: 12, booking_max_advance_days: 60 };
    const guardado = { ...settings, ...respuesta };
    base({ "GET /local/settings": [{ cuerpo: { settings } }], "PATCH /local/settings": () => ({ cuerpo: { settings: guardado } }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    const campo = await habilitado(screen.findByLabelText(etiqueta));
    await u.clear(campo);
    await u.type(campo, valor);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toHaveFocus();
    await waitFor(() => {
      const evento = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(evento);
      expect(evento.defaultPrevented).toBe(false);
    });
  });

  it.each([
    ["vacío", "", /necesita un identificador/],
    ["repetido", "obra_social", /no pueden repetirse/],
  ])("un identificador %s marca ese campo, lo asocia con el mensaje y le da el foco", async (_n, escrito, mensaje) => {
    base();
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    await u.click(await habilitado(screen.findByRole("button", { name: "Agregar dato adicional" })));
    const campo = screen.getByLabelText("Identificador del dato 2");
    if (escrito !== "") await u.type(campo, escrito);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(campo).toHaveFocus();
    expect(campo).toBeInvalid();
    expect(campo).toHaveAccessibleDescription(mensaje);
    expect(screen.getByLabelText("Identificador del dato 1")).toBeValid();
  });

  it("quitar un dato lleva el foco a Agregar, y un fallo del guardado lo lleva al mensaje", async () => {
    base({ "PATCH /local/settings": () => ({ status: 500 }) });
    const u = userEvent.setup();
    montarPantalla(<PaginaLocal />);
    await u.click(await habilitado(screen.findByRole("button", { name: "Quitar dato 1" })));
    expect(screen.getByRole("button", { name: "Agregar dato adicional" })).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveFocus();
  });

  it("arriba del título hay un enlace para volver a Hoy", async () => {
    base();
    montarPantalla(<PaginaLocal />);
    const volver = screen.getByRole("link", { name: "Volver a Hoy" });
    expect(volver).toHaveAttribute("href", "/");
    expect(volver.compareDocumentPosition(screen.getByRole("heading", { level: 1 })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("PaginaLocal: datos de salud", () => {
  it("donde se definen los datos adicionales avisa que no se carguen datos de salud", async () => {
    base();
    montarPantalla(<PaginaLocal />);
    expect(await screen.findByRole("group", { name: "Datos adicionales de clientes" })).toHaveTextContent(
      "No deben cargarse datos de salud ni otros sensibles.",
    );
  });
});
