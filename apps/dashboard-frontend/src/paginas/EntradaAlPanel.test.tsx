import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ProveedorSesion } from "../auth/SesionContext";
import { instalarBackend, sesionDe, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { calculado, escribirHoja } from "../test/estilos";

const FRASE = "una frase larga y unica 58";
const INVITACION = "11111111-2222-3333-4444-555555555555";
const NEGOCIOS = [
  { id: "t-1", nombre: "Norte", is_owner: true },
  { id: "t-2", nombre: "Sur", is_owner: false },
];

const falla = (status: number, codigo: string, mensaje = "x"): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje } },
});
/** Una respuesta que no llega: deja la pantalla en su estado de espera. */
const colgada: ManejadorFalso = () => new Promise<RespuestaFalsa>(() => undefined);

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

function montar(ruta: string) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <App />
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

async function ingresar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.type(await screen.findByLabelText("Email"), "ana@negocio.com");
  await usuario.type(screen.getByLabelText("Contraseña"), "secreta123456");
  await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
}

function sinMenu() {
  expect(screen.getByRole("main")).toHaveClass("entrada");
  expect(screen.getByText("Agendemos")).toBeInTheDocument();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
}

describe("Ingresar", () => {
  it("logo, título sin menú y los dos encabezados", async () => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montar("/login");

    expect(await screen.findByRole("heading", { level: 1, name: "Hola de nuevo." })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Iniciar sesión" })).toBeInTheDocument();
    sinMenu();
  });

  it("credenciales mal: el error va en la contraseña, que recibe el foco, sin decir si la cuenta existe", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [falla(401, "credenciales_invalidas")],
    });
    montar("/login");
    await ingresar(usuario);

    expect(await screen.findByRole("alert")).toHaveTextContent("El email o la contraseña no coinciden.");
    const campo = screen.getByLabelText("Contraseña");
    expect(campo).toHaveFocus();
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription("El email o la contraseña no coinciden.");
  });

  it("mientras ingresa, el botón lo dice y queda deshabilitado", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/login": colgada });
    montar("/login");
    await ingresar(usuario);

    expect(screen.getByRole("button", { name: "Ingresando…" })).toBeDisabled();
  });
});

describe("Segundo factor", () => {
  const paso = { siguiente_paso: "verificar_mfa", factor_id: "factor-totp", expira_en: 60 };

  async function llegar(verificar: ManejadorFalso | RespuestaFalsa[]) {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: paso }],
      "POST /auth/mfa/verificar": verificar,
    });
    montar("/login");
    await ingresar(usuario);
    await screen.findByRole("heading", { level: 1, name: "Un paso más." });
    return usuario;
  }

  it("código mal: error en el campo, con el foco y el número seleccionado", async () => {
    const usuario = await llegar([falla(401, "codigo_mfa_invalido")]);
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es. Probá con el nuevo.");
    const campo = screen.getByLabelText<HTMLInputElement>("Código de 6 dígitos");
    expect(campo).toHaveFocus();
    expect([campo.selectionStart, campo.selectionEnd]).toEqual([0, 6]);
  });

  it("mientras verifica, el botón lo dice; y se puede volver a ingresar", async () => {
    const usuario = await llegar(colgada);
    expect(screen.getByRole("link", { name: "Volver a ingresar" })).toHaveAttribute("href", "/login");
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar" }));

    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
  });
});

describe("Recuperar y contraseña nueva", () => {
  it("mientras manda, el botón lo dice", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/recuperar": colgada });
    montar("/recuperar");
    expect(await screen.findByRole("heading", { level: 1, name: "¿Te olvidaste?" })).toBeInTheDocument();
    sinMenu();
    await usuario.type(screen.getByLabelText("Email"), "ana@negocio.com");
    await usuario.click(screen.getByRole("button", { name: "Mandame el enlace" }));

    expect(screen.getByRole("button", { name: "Mandando…" })).toBeDisabled();
  });

  async function guardar(nueva: string, repetida: string, respuesta?: ManejadorFalso | RespuestaFalsa[]) {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/recuperar/confirmar": respuesta ?? colgada,
    });
    window.history.replaceState(null, "", "/recuperar/nueva#token_hash=abc");
    montar("/recuperar/nueva");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), nueva);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), repetida);
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));
  }

  it.each([
    ["corta", "corta", "Contraseña nueva", "al menos 12 caracteres"],
    [FRASE, `${FRASE}!`, "Repetí la contraseña", "No coinciden."],
  ])("el error de %s queda en su campo, con el foco", async (nueva, repetida, etiqueta, texto) => {
    await guardar(nueva, repetida);

    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(screen.getByLabelText(etiqueta)).toHaveFocus();
    expect(screen.getByLabelText(etiqueta)).toHaveAttribute("aria-invalid", "true");
  });

  it("mientras guarda, el botón lo dice", async () => {
    await guardar(FRASE, FRASE);

    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(screen.getByRole("heading", { level: 1, name: "Nueva contraseña" })).toBeInTheDocument();
  });
});

describe("Elegir negocio", () => {
  it("cada fila se llama como el negocio y describe el rol", async () => {
    instalarBackend({
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", tenant_id: "", is_owner: false, aal: "aal1" } }],
      "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
    });
    montar("/elegir-negocio");

    expect(await screen.findByRole("heading", { level: 1, name: "¿A cuál entrás?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Norte" })).toHaveAccessibleDescription("Dueño");
    expect(screen.getByRole("button", { name: "Sur" })).toHaveAccessibleDescription("Equipo");
    expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument();
    sinMenu();
  });

  it("mientras carga muestra bloques con aria-busy y el aviso para lectores", () => {
    instalarBackend({ "GET /auth/sesion": colgada });
    montar("/elegir-negocio");

    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    expect(document.querySelector(".entrada-esqueleto")).toHaveAttribute("aria-busy", "true");
  });
});

describe("Invitación", () => {
  it("«No soy yo» cierra la sesión y vuelve a Ingresar", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })],
      "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
      "POST /auth/logout": [{ status: 204 }],
    });
    montar(`/invitaciones/${INVITACION}`);
    expect(await screen.findByRole("heading", { level: 1, name: "Te invitaron." })).toBeInTheDocument();
    await usuario.click(await screen.findByRole("button", { name: "No soy yo" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Hola de nuevo." })).toBeInTheDocument();
    expect(backend.cuantas("POST /auth/logout")).toBe(1);
  });

  it("sin sesión no ofrece «No soy yo»", async () => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montar(`/invitaciones/${INVITACION}`);

    expect(await screen.findByText(/primero te vamos a pedir/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "No soy yo" })).not.toBeInTheDocument();
  });

  it("la invitación vencida de una cuenta nueva dice qué hacer", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/invitacion/aceptar": [falla(400, "invitacion_invalida")],
    });
    montar("/invitacion?token_hash=abc");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: "Crear mi cuenta" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("venció. Pedí que te inviten de nuevo.");
  });
});

describe("Alta del segundo factor: cargando y error", () => {
  const paso = { siguiente_paso: "enrolar_mfa", expira_en: 60 };
  const factor = { factor_id: "factor-totp", qr_code: "data:,", secret: "CLAVE", uri: "x" };

  async function llegar(enrolar: ManejadorFalso | RespuestaFalsa[], verificar: ManejadorFalso | RespuestaFalsa[] = colgada) {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: paso }],
      "POST /auth/mfa/enrolar": enrolar,
      "POST /auth/mfa/verificar": verificar,
    });
    montar("/login");
    await ingresar(usuario);
    await screen.findByRole("heading", { level: 1, name: "Configurá la verificación en dos pasos" });
    return usuario;
  }

  it("mientras llega el código QR hay un bloque con aria-busy y no se puede activar", async () => {
    await llegar(colgada);

    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    expect(document.querySelector(".entrada-qr")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Activar" })).toBeDisabled();
  });

  it("si no se puede empezar, lo avisa y deja de mostrar que carga", async () => {
    await llegar([falla(503, "auth_no_disponible", "Autenticación no disponible por el momento")]);

    expect(await screen.findByRole("alert")).toHaveTextContent("Autenticación no disponible");
    expect(document.querySelector(".entrada-qr")).toBeNull();
    expect(screen.getByRole("button", { name: "Activar" })).toBeDisabled();
  });

  it("código mal: error en el campo, con el foco", async () => {
    const usuario = await llegar([{ cuerpo: factor }], [falla(401, "codigo_mfa_invalido")]);
    await screen.findByRole("img");
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Activar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es.");
    expect(screen.getByLabelText("Código de 6 dígitos")).toHaveFocus();
  });

  it("mientras activa, el botón lo dice", async () => {
    const usuario = await llegar([{ cuerpo: factor }]);
    await screen.findByRole("img");
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Activar" }));

    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
  });
});

describe("Contraseña nueva: código del segundo factor mal", () => {
  it("el error queda en el campo del código, con el foco", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/recuperar/confirmar": [
        falla(422, "codigo_mfa_requerido"),
        falla(401, "codigo_mfa_invalido", "El código de verificación es incorrecto o venció"),
      ],
    });
    window.history.replaceState(null, "", "/recuperar/nueva#token_hash=abc");
    montar("/recuperar/nueva");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));
    await usuario.type(await screen.findByLabelText("Código de verificación"), "111111");
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("incorrecto o venció");
    expect(screen.getByLabelText("Código de verificación")).toHaveFocus();
  });
});

describe("Elegir negocio: vacío y error", () => {
  const sinElegir = { cuerpo: { user_id: "u-1", tenant_id: "", is_owner: false, aal: "aal1" } };

  it("sin ningún negocio muestra «Sin acceso» con cómo salir", async () => {
    instalarBackend({ "GET /auth/sesion": [sinElegir], "GET /auth/negocios": [{ cuerpo: { negocios: [] } }] });
    montar("/elegir-negocio");

    expect(await screen.findByRole("heading", { level: 1, name: "Sin acceso" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument();
    sinMenu();
  });

  it("si la lista no carga, lo avisa y deja probar de nuevo", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [sinElegir],
      "GET /auth/negocios": [falla(500, "error_interno"), { cuerpo: { negocios: NEGOCIOS } }],
    });
    montar("/elegir-negocio");
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo se trabó. No pudimos cargar tus negocios.");
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));

    expect(await screen.findByRole("button", { name: "Norte" })).toBeInTheDocument();
  });

  async function elegirNorte(entrar: ManejadorFalso | RespuestaFalsa[]) {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [sinElegir],
      "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
      "POST /auth/negocios/t-1/entrar": entrar,
    });
    montar("/elegir-negocio");
    await usuario.click(await screen.findByRole("button", { name: "Norte" }));
  }

  it("mientras entra, las filas quedan deshabilitadas", async () => {
    await elegirNorte(colgada);

    expect(screen.getByRole("button", { name: "Norte" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Sur" })).toBeDisabled();
  });

  it("si no se puede entrar, lo avisa y deja elegir de nuevo", async () => {
    await elegirNorte([falla(503, "auth_no_disponible", "Autenticación no disponible por el momento")]);

    expect(await screen.findByRole("alert")).toHaveTextContent("Autenticación no disponible");
    expect(screen.getByRole("button", { name: "Norte" })).toBeEnabled();
  });
});

describe("Invitación: cargando y error", () => {
  const conSesion = {
    "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })],
    "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
  };
  const ACEPTAR = `POST /auth/invitaciones/${INVITACION}/aceptar`;

  it("mientras no se sabe si hay sesión, no se puede aceptar", async () => {
    const api = instalarBackend({ "GET /auth/sesion": colgada });
    montar(`/invitaciones/${INVITACION}`);

    const boton = screen.getByRole("button", { name: "Aceptar invitación" });
    expect(boton).toHaveAttribute("aria-disabled", "true");
    await userEvent.setup().click(boton);
    expect(api.cuantas(ACEPTAR)).toBe(0);
  });

  it("mientras acepta, lo dice y no deja cambiar de cuenta", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ ...conSesion, [ACEPTAR]: colgada });
    montar(`/invitaciones/${INVITACION}`);
    await screen.findByRole("button", { name: "No soy yo" });
    await usuario.click(screen.getByRole("button", { name: "Aceptar invitación" }));

    // `aria-disabled` y no `disabled`: conserva el foco mientras espera.
    expect(screen.getByRole("button", { name: "Aceptando…" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Aceptando…" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "No soy yo" })).toBeDisabled();
  });

  it("un rechazo se avisa y deja reintentar", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ ...conSesion, [ACEPTAR]: [falla(403, "sin_permiso", "Autenticación no disponible")] });
    montar(`/invitaciones/${INVITACION}`);
    await screen.findByRole("button", { name: "No soy yo" });
    await usuario.click(screen.getByRole("button", { name: "Aceptar invitación" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Autenticación no disponible");
    expect(screen.getByRole("button", { name: "Aceptar invitación" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Aceptar invitación" })).toHaveAttribute("aria-disabled", "false");
  });

  it("sin cuenta: mientras crea, el botón lo dice", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/invitacion/aceptar": colgada });
    montar("/invitacion?token_hash=abc");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: "Crear mi cuenta" }));

    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
  });
});

describe("Carga del panel", () => {
  it("una ruta protegida muestra los bloques mientras resuelve la sesión", () => {
    instalarBackend({ "GET /auth/sesion": colgada });
    montar("/");

    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    expect(document.querySelector(".entrada-esqueleto")).toHaveAttribute("aria-busy", "true");
  });
});

describe("Invitación sin cuenta: foco en el campo con error", () => {
  const debil = falla(422, "contrasena_debil");

  it.each([
    ["la política", "corta", "corta", "Contraseña nueva", "al menos 12 caracteres"],
    ["«no coinciden»", FRASE, `${FRASE}!`, "Repetí la contraseña", "no coinciden"],
    ["la contraseña débil", FRASE, FRASE, "Contraseña nueva", "Esa contraseña no sirve"],
  ])("el error de %s queda en su campo, inválido y con el foco", async (_caso, nueva, repetida, etiqueta, texto) => {
    const usuario = userEvent.setup();
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/invitacion/aceptar": [debil] });
    montar("/invitacion?token_hash=abc");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), nueva);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), repetida);
    await usuario.click(screen.getByRole("button", { name: "Crear mi cuenta" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    const campo = screen.getByLabelText(etiqueta);
    expect(campo).toHaveFocus();
    expect(campo).toHaveAttribute("aria-invalid", "true");
  });
});

describe("Sin red al abrir el panel", () => {
  it("no va al ingreso: lo avisa y deja reintentar", async () => {
    const usuario = userEvent.setup();
    let pedidos = 0;
    instalarBackend({
      "GET /auth/sesion": () => {
        if (pedidos++ === 0) throw new TypeError("sin red");
        return sesionDe({ is_owner: false, aal: "aal1" });
      },
      "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
    });
    montar("/");

    expect(await screen.findByRole("alert")).toHaveTextContent("Sin conexión. Revisá internet y probá de nuevo.");
    expect(screen.queryByRole("heading", { name: "Iniciar sesión" })).not.toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
  });
});

describe("Sin red al elegir negocio y al confirmar el email", () => {
  const sinElegir = { cuerpo: { user_id: "u-1", tenant_id: "", is_owner: false, aal: "aal1" } };
  const ENLACE = "tok".concat("-de-prueba");

  /** La primera vez no hay red; el reintento queda retenido hasta que el test lo suelta. */
  function sinRedUnaVez(despues: RespuestaFalsa) {
    let pedidos = 0;
    let soltar: () => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((ok) => (soltar = () => ok(despues)));
    const manejador: ManejadorFalso = () => {
      if (pedidos++ === 0) throw new TypeError("sin red");
      return retenida;
    };
    return { manejador, soltar: () => soltar() };
  }

  async function reintentarDosVeces(usuario: ReturnType<typeof userEvent.setup>) {
    expect(await screen.findByRole("heading", { level: 1, name: "Algo se trabó." })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Sin conexión. Revisá internet y probá de nuevo.");
    sinMenu();
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));

    const boton = screen.getByRole("button", { name: "Reintentando…" });
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(boton).toHaveFocus();
    await usuario.click(boton);
  }

  it("/elegir-negocio: no va al ingreso, y al reintentar muestra los negocios", async () => {
    const usuario = userEvent.setup();
    const red = sinRedUnaVez(sinElegir);
    const backend = instalarBackend({
      "GET /auth/sesion": red.manejador,
      "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
    });
    montar("/elegir-negocio");
    await reintentarDosVeces(usuario);

    expect(backend.cuantas("GET /auth/sesion")).toBe(2);
    red.soltar();
    expect(await screen.findByRole("button", { name: "Norte" })).toBeInTheDocument();
  });

  it("/cuenta/confirmar-email: conserva el enlace mientras reintenta y lo confirma después", async () => {
    const usuario = userEvent.setup();
    const red = sinRedUnaVez(sesionDe({ is_owner: false, aal: "aal1" }));
    const backend = instalarBackend({
      "GET /auth/sesion": red.manejador,
      "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
      "POST /cuenta/email/confirmar": colgada,
    });
    window.history.replaceState(null, "", `/cuenta/confirmar-email#token=${ENLACE}`);
    montar("/cuenta/confirmar-email");
    await reintentarDosVeces(usuario);

    expect(backend.cuantas("GET /auth/sesion")).toBe(2);
    expect(window.location.hash).toBe("");
    red.soltar();
    await usuario.click(await screen.findByRole("button", { name: "Confirmar cambio de email" }));
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(backend.llamadas.at(-1)?.cuerpo).toEqual({ token: ENLACE });
  });
});

describe("Textos de cada pantalla de entrada", () => {
  it("segundo factor: qué pide", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: { siguiente_paso: "verificar_mfa", factor_id: "factor-totp", expira_en: 60 } }],
    });
    montar("/login");
    await ingresar(usuario);

    expect(await screen.findByText("Escribí el código de 6 dígitos de tu app autenticadora.")).toBeInTheDocument();
  });

  it("alta del segundo factor: instrucciones, imagen con nombre y clave a mano", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: { siguiente_paso: "enrolar_mfa", expira_en: 60 } }],
      "POST /auth/mfa/enrolar": [{ cuerpo: { factor_id: "factor-totp", qr_code: "data:,", secret: "CLAVE", uri: "x" } }],
    });
    montar("/login");
    await ingresar(usuario);

    expect(await screen.findByRole("img", { name: "Código QR para la app autenticadora" })).toBeInTheDocument();
    expect(screen.getByText(/Escaneá el código QR con tu app autenticadora/)).toBeInTheDocument();
    expect(screen.getByText(/Cargá esta clave a mano/)).toHaveTextContent("CLAVE");
  });

  it("recuperar: para qué sirve, y la respuesta que no dice si la cuenta existe", async () => {
    const usuario = userEvent.setup();
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/recuperar": [{ status: 202 }] });
    montar("/recuperar");
    expect(await screen.findByText("Te mandamos un enlace para crear una contraseña nueva.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver" })).toHaveAttribute("href", "/login");
    await usuario.type(screen.getByLabelText("Email"), "ana@negocio.com");
    await usuario.click(screen.getByRole("button", { name: "Mandame el enlace" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Si ese email tiene cuenta, te llega un enlace. Vence en una hora y se usa una sola vez.",
    );
  });

  it("contraseña nueva: el paso del segundo factor y el final con las sesiones cerradas", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/recuperar/confirmar": [
        falla(422, "codigo_mfa_requerido"),
        { cuerpo: { contrasena_cambiada: true, otras_sesiones_cerradas: true } },
      ],
    });
    window.history.replaceState(null, "", "/recuperar/nueva#token_hash=abc");
    montar("/recuperar/nueva");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));
    expect(await screen.findByText(/Tu cuenta tiene verificación en dos pasos/)).toBeInTheDocument();
    await usuario.type(screen.getByLabelText("Código de verificación"), "111111");
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Cerramos tus sesiones abiertas");
  });

  it.each([
    ["/recuperar/nueva", "El enlace para recuperar la contraseña no es válido."],
    ["/invitacion", "El enlace de invitación no es válido. Pedí que te envíen una invitación nueva."],
  ])("%s sin enlace: lo avisa", async (ruta, texto) => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montar(ruta);

    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
  });

  it.each([
    ["/invitacion?token_hash=abc", "Elegí una contraseña para tu cuenta."],
    [`/invitaciones/${INVITACION}`, "Te invitaron a sumarte al equipo de un negocio con tu cuenta."],
  ])("%s: qué se está aceptando", async (ruta, texto) => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montar(ruta);

    expect(await screen.findByText(texto)).toBeInTheDocument();
  });

  it("sin acceso: por qué y qué hacer", async () => {
    instalarBackend({
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", tenant_id: "", is_owner: false, aal: "aal1" } }],
      "GET /auth/negocios": [{ cuerpo: { negocios: [] } }],
    });
    montar("/elegir-negocio");

    expect(await screen.findByText(/Tu cuenta no tiene acceso a ningún negocio/)).toHaveTextContent(
      "pedí que te inviten de nuevo",
    );
  });
});

/** El servidor contesta bien pero con algo que no se puede leer: cada pantalla tiene su texto para eso. */
describe("Respuesta ilegible: cada pantalla avisa con su texto", () => {
  function ilegible(ruta: string, resto: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], ...resto });
    const falso = globalThis.fetch;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) =>
      new URL(String(entrada), "http://localhost").pathname === ruta
        ? Promise.resolve(new Response("<html>", { status: 200 }))
        : falso(entrada, init),
    );
    return userEvent.setup();
  }
  const aviso = async (texto: string) => expect(await screen.findByRole("alert")).toHaveTextContent(texto);
  /** Lo que guarda algo no afirma que falló. */
  const sinSaber = async () => {
    expect(await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  };

  async function contrasenas(usuario: ReturnType<typeof userEvent.setup>, boton: string) {
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: boton }));
  }

  it("ingresar", async () => {
    const usuario = ilegible("/auth/login");
    montar("/login");
    await ingresar(usuario);
    await aviso("No se pudo iniciar sesión");
  });

  it.each([
    ["verificar_mfa", "/auth/mfa/verificar", "Verificar", "No se pudo verificar el código"],
    ["enrolar_mfa", "/auth/mfa/verificar", "Activar", null],
    ["enrolar_mfa", "/auth/mfa/enrolar", null, "No se pudo iniciar la configuración de MFA"],
  ])("segundo factor (%s, %s)", async (paso, ruta, boton, texto) => {
    const usuario = ilegible(ruta, {
      "POST /auth/login": [{ cuerpo: { siguiente_paso: paso, factor_id: "factor-totp", expira_en: 60 } }],
      "POST /auth/mfa/enrolar": [{ cuerpo: { factor_id: "factor-totp", qr_code: "data:,", secret: "CLAVE", uri: "x" } }],
    });
    montar("/login");
    await ingresar(usuario);
    if (boton !== null) {
      if (paso === "enrolar_mfa") await screen.findByRole("img");
      await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
      await usuario.click(screen.getByRole("button", { name: boton }));
    }
    if (texto === null) await sinSaber();
    else await aviso(texto);
  });

  it("recuperar", async () => {
    const usuario = ilegible("/auth/recuperar");
    montar("/recuperar");
    await usuario.type(await screen.findByLabelText("Email"), "ana@negocio.com");
    await usuario.click(screen.getByRole("button", { name: "Mandame el enlace" }));
    await aviso("No pudimos enviar el enlace. Probá de nuevo en un rato.");
  });

  it("contraseña nueva", async () => {
    const usuario = ilegible("/auth/recuperar/confirmar");
    window.history.replaceState(null, "", "/recuperar/nueva#token_hash=abc");
    montar("/recuperar/nueva");
    await contrasenas(usuario, "Guardar contraseña");
    await sinSaber();
  });

  it("invitación sin cuenta", async () => {
    const usuario = ilegible("/auth/invitacion/aceptar");
    montar("/invitacion?token_hash=abc");
    await contrasenas(usuario, "Crear mi cuenta");
    await sinSaber();
  });

  it("invitación a una cuenta que ya existe", async () => {
    const usuario = ilegible(`/auth/invitaciones/${INVITACION}/aceptar`);
    montar(`/invitaciones/${INVITACION}`);
    await usuario.click(await screen.findByRole("button", { name: "Aceptar invitación" }));
    expect(await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("estilos de la entrada", () => {
  const leer = (ruta: string) => readFileSync(join(import.meta.dirname, "..", ruta), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const hoja = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hoja, leer("compartido/ui/tokens.css") + leer("compartido/ui/componentes.css") + leer("compartido/entrada.css"));
    document.head.append(hoja);
  });
  afterAll(() => hoja.remove());

  const estilo = (html: string, selector: string) => {
    const caja = document.body.appendChild(document.createElement("div"));
    caja.innerHTML = html;
    const elemento = caja.querySelector(selector)!;
    const medidas = { alto: calculado(elemento, "min-height"), animacion: getComputedStyle(elemento).animation };
    caja.remove();
    return medidas;
  };

  it.each([
    ['<main class="entrada"><input class="ui-control"></main>', "input", "48px"],
    ['<main class="entrada"><button class="ui-boton">a</button></main>', "button", "48px"],
    ['<main class="entrada"><ul class="lista-negocios"><li><button>a</button></li></ul></main>', "button", "64px"],
    ['<main class="entrada"><button class="entrada-enlace ui-enlace-suelto">a</button></main>', "button", "44px"],
    ['<main class="entrada"><a class="ui-enlace-suelto" href="/">a</a></main>', "a", "44px"],
  ])("lo que se toca mide 44 px o más: %s", (html, selector, alto) => {
    expect(estilo(html, selector).alto).toBe(alto);
  });

  it("los bloques de carga recién aparecen a los 300 ms", () => {
    expect(leer("compartido/entrada.css")).toMatch(/animation: entrada-aparecer 0s linear 300ms both/);
  });
});

describe("sin saber si el envío sin sesión se guardó", () => {
  const RED = () => Promise.reject(new TypeError("red"));
  const CAIDO = () => ({ status: 500 });
  const pantallas = [
    { nombre: "crear la cuenta", ruta: "/invitacion?token_hash=abc", envio: "POST /auth/invitacion/aceptar", boton: "Crear mi cuenta" },
    { nombre: "contraseña nueva", ruta: "/recuperar/nueva", envio: "POST /auth/recuperar/confirmar", boton: "Guardar contraseña" },
  ];
  const casos = pantallas.flatMap((p) => [
    { ...p, falla: "corte de red", respuesta: RED },
    { ...p, falla: "un 500", respuesta: CAIDO },
  ]);

  it.each(casos)("$nombre con $falla: solo deja ver cómo quedó, sin reenviar, y lleva al ingreso", async (caso) => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_SESION], [caso.envio]: caso.respuesta });
    if (caso.ruta === "/recuperar/nueva") window.history.replaceState(null, "", "/recuperar/nueva#token_hash=abc");
    montar(caso.ruta);
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), FRASE);
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), FRASE);
    await usuario.click(screen.getByRole("button", { name: caso.boton }));

    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    const botones = within(aviso).getAllByRole("button");
    expect(botones.map((b) => b.textContent)).toEqual(["Ver cómo quedó"]);
    expect(botones[0]).toHaveFocus();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: caso.boton, hidden: true })).toBeDisabled();

    await usuario.click(botones[0]!);
    expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
    expect(backend.cuantas(caso.envio)).toBe(1);
  });

  it.each([
    ["corte de red", RED],
    ["un 500", CAIDO],
  ])("activar el segundo factor con %s: no dice que falló", async (_, respuesta) => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: { siguiente_paso: "enrolar_mfa", expira_en: 3600 } }],
      "POST /auth/mfa/enrolar": [{ cuerpo: { factor_id: "factor-totp", qr_code: "data:,", secret: "ABC" } }],
      "POST /auth/mfa/verificar": respuesta,
    });
    montar("/login");
    await ingresar(usuario);
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Activar" }));
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    const boton = within(aviso).getByRole("button", { name: "Ver cómo quedó" });
    expect(boton).toHaveFocus();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await usuario.click(boton);
    expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(1);
  });
});
