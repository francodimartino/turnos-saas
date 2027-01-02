/**
 * Dos pestañas del mismo navegador comparten las cookies. La primera es la pantalla montada; la segunda, otra copia de
 * los módulos que ingresa y sale con el código real.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { login, verificarMfa } from "../api/auth";
import { ErrorApi, solicitar } from "../api/cliente";
import { fijarNegocio, negocioActivo } from "../api/negocioActivo";
import { entregar, enviados, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { instalarBackend, retenida, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { invitacionPendiente, recordarInvitacion } from "./invitacionPendiente";
import { ProveedorSesion, useSesion } from "./SesionContext";

instalarCanal();

const ID = "cccccccc-0000-4000-8000-000000000003";
const OTRO_ID = "dddddddd-0000-4000-8000-000000000004";
const MFA: RespuestaFalsa = { status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } };

/** De quién son las cookies del navegador. */
let quien: string | null;
/** Ingresó una cuenta con segundo factor y todavía no lo completó. */
let faltaMfa: boolean;

beforeEach(() => {
  quien = "ana";
  faltaMfa = false;
  mostrados = [];
  vaciarCanal();
  window.localStorage.clear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  mostrar("visible");
});

const sesion = (): RespuestaFalsa =>
  quien === null
    ? SIN_SESION
    : faltaMfa
      ? MFA
      : { cuerpo: { user_id: quien, tenant_id: "t-1", is_owner: false, aal: "aal1", permisos: [] } };

function servidor(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
  return instalarBackend({
    "GET /auth/sesion": sesion,
    "GET /auth/cuenta": () => (quien === null ? SIN_SESION : { cuerpo: { user_id: quien } }),
    "GET /auth/negocios": [{ cuerpo: { negocios: [{ id: "t-1", nombre: "Peluquería", is_owner: false }] } }],
    "POST /auth/refrescar": () => (quien === null ? SIN_SESION : { cuerpo: {} }),
    "POST /auth/login": (cuerpo) => {
      quien = (cuerpo as { email: string }).email.split("@")[0] ?? null;
      return { cuerpo: { siguiente_paso: "listo" } };
    },
    "POST /auth/logout": () => {
      quien = null;
      return { status: 204 };
    },
    "POST /auth/mfa/verificar": () => {
      faltaMfa = false;
      return { cuerpo: {} };
    },
    "POST /turnos": [{}],
    "GET /turnos": [{}],
    ...rutas,
  });
}

/** Todo lo que llegó a mostrar la primera pestaña. */
let mostrados: string[];
let recargar: () => Promise<unknown>;

function Pantalla() {
  const { estado, recargar: volverALeer } = useSesion();
  useEffect(() => {
    recargar = volverALeer;
  });
  mostrados.push(estado.estado === "activa" ? estado.sesion.userId : estado.estado);
  if (estado.estado !== "activa") return <p data-testid="estado">{estado.estado}</p>;
  return (
    <div key={estado.sesion.userId}>
      <p data-testid="estado">{estado.sesion.userId}</p>
      <input aria-label="Nota" />
    </div>
  );
}

async function primeraPestana() {
  const vista = render(
    <ProveedorSesion>
      <Pantalla />
    </ProveedorSesion>,
  );
  await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("ana"));
  await userEvent.setup().type(screen.getByLabelText("Nota"), "a medio escribir");
  return vista;
}

/** Otra copia de los módulos: su propio estado de sesión, las mismas cookies y el mismo `localStorage`. */
async function segundaPestana() {
  vi.resetModules();
  const auth = await import("../api/auth");
  /** El `sessionStorage` es de cada pestaña; acá hay uno solo, así que se repone el de la primera. */
  const conSuPropioNegocio = async (pedido: () => Promise<unknown>) => {
    const antes = negocioActivo();
    await pedido().catch(() => undefined);
    if (antes !== null) fijarNegocio(antes);
  };
  return {
    ingresar: (nombre: string) => act(() => conSuPropioNegocio(() => auth.login(`${nombre}@n.com`, "clave"))),
    salir: () => act(() => conSuPropioNegocio(() => auth.cerrarSesion())),
    fijarContrasena: () => act(() => conSuPropioNegocio(() => auth.fijarContrasena("enlace", "clave"))),
    verificar: () => act(() => conSuPropioNegocio(() => auth.verificarMfa("f", "123456"))),
  };
}

function mostrar(estado: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { value: estado, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

const llegaElAviso = () => act(async () => entregar());
const enPantalla = (texto: string) => waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent(texto));
const guardar = () => solicitar("/turnos", { metodo: "POST", cuerpo: {} }).catch((e: unknown) => e);

describe("otra pestaña cambia la persona o cierra la sesión", () => {
  it("ingresa otra persona: sin tocar nada, la pantalla pasa a su sesión y no queda lo escrito", async () => {
    servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();

    await enPantalla("berta");
    expect(screen.getByLabelText("Nota")).toHaveValue("");
  });

  it("cierra sesión: la pantalla vuelve al ingreso", async () => {
    servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.salir();
    await llegaElAviso();

    await enPantalla("anonima");
    expect(screen.queryByLabelText("Nota")).not.toBeInTheDocument();
    expect(negocioActivo()).toBeNull();
  });

  it("lo que se intenta guardar mientras se comprueba no sale a nombre de la nueva", async () => {
    const lenta = retenida();
    let cargas = 0;
    const api = servidor({ "GET /auth/sesion": () => (++cargas === 2 ? lenta.manejador() : sesion()) });
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();

    const guardado = guardar();
    await lenta.responder(sesion());

    expect(await guardado).toBeInstanceOf(ErrorApi);
    expect(api.cuantas("POST /turnos")).toBe(0);
  });

  it("una respuesta pendiente no se entrega", async () => {
    const lenta = retenida();
    servidor({ "GET /turnos": lenta.manejador });
    await primeraPestana();
    const pedido = solicitar("/turnos").then(
      () => "entregada",
      () => "descartada",
    );
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();
    await lenta.responder({ cuerpo: { turnos: [] } });

    expect(await pedido).toBe("descartada");
  });

  it("la respuesta que llega antes de saber de quién es la sesión espera", async () => {
    const turnos = retenida();
    const comprobacion = retenida();
    let cargas = 0;
    servidor({ "GET /turnos": turnos.manejador, "GET /auth/sesion": () => (++cargas === 2 ? comprobacion.manejador() : sesion()) });
    await primeraPestana();
    let resultado = "en el aire";
    const pedido = solicitar("/turnos").then(
      () => (resultado = "entregada"),
      () => (resultado = "descartada"),
    );
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();
    await turnos.responder({ cuerpo: { turnos: [] } });
    expect(resultado).toBe("en el aire");

    await comprobacion.responder(sesion());
    await pedido;
    expect(resultado).toBe("descartada");
  });

  it("si no se puede saber, lo leído se descarta y lo guardado se informa", async () => {
    const turnos = retenida();
    const alta = retenida();
    let cargas = 0;
    servidor({
      "GET /turnos": turnos.manejador,
      "POST /turnos": alta.manejador,
      "GET /auth/sesion": () => (++cargas === 1 ? sesion() : { status: 503 }),
    });
    await primeraPestana();
    const leido = solicitar("/turnos").then(
      () => "entregada",
      () => "descartada",
    );
    const guardado = solicitar("/turnos", { metodo: "POST", cuerpo: {} }).then(
      () => "entregada",
      () => "descartada",
    );
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();
    await turnos.responder({ cuerpo: { turnos: [] } });
    await alta.responder({ cuerpo: {} });

    expect(await leido).toBe("descartada");
    expect(await guardado).toBe("entregada");
  });

  it("si llega otro aviso mientras se comprueba, se vuelve a preguntar", async () => {
    const lenta = retenida();
    let cargas = 0;
    servidor({ "GET /auth/sesion": () => (++cargas === 2 ? lenta.manejador() : sesion()) });
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    await llegaElAviso();
    const vieja = sesion();
    await otra.ingresar("berta");
    await llegaElAviso();
    await lenta.responder(vieja);

    await enPantalla("berta");
  });
});

describe("la misma persona en otra pestaña", () => {
  it("no pierde lo que estaba escribiendo ni su negocio, y puede seguir guardando", async () => {
    const api = servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    const antes = api.cuantas("GET /auth/sesion");
    await llegaElAviso();
    await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(antes + 1));
    await act(async () => {
      await guardar();
    });

    expect(screen.getByLabelText("Nota")).toHaveValue("a medio escribir");
    expect(negocioActivo()).toBe("t-1");
    expect(api.cuantas("POST /turnos")).toBe(1);
  });

  it("con el segundo factor a medias no se guarda nada ni se pierde la pantalla; al completarlo, sigue", async () => {
    const api = servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    faltaMfa = true;
    await llegaElAviso();
    await act(async () => {
      expect(await guardar()).toMatchObject({ codigo: "mfa_requerida" });
    });
    expect(api.cuantas("POST /turnos")).toBe(0);
    expect(screen.getByLabelText("Nota")).toHaveValue("a medio escribir");

    await otra.verificar();
    await llegaElAviso();
    await act(async () => {
      await guardar();
    });
    expect(api.cuantas("POST /turnos")).toBe(1);
    expect(screen.getByLabelText("Nota")).toHaveValue("a medio escribir");
  });

  it("cuando otra persona completa su segundo factor, la pantalla pasa a su sesión sin tocar nada", async () => {
    servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    faltaMfa = true;
    await llegaElAviso();
    expect(screen.getByLabelText("Nota")).toHaveValue("a medio escribir");

    await otra.verificar();
    await llegaElAviso();
    await enPantalla("berta");
  });

  it("el aviso no lleva ningún dato de la cuenta", async () => {
    servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    await llegaElAviso();

    expect(enviados).toEqual([window.localStorage.getItem("marca-de-sesion")]);
    expect(enviados[0]).toMatch(/^[0-9a-z]+$/);
    expect(Object.keys(window.localStorage)).toEqual(["marca-de-sesion"]);
  });

  it("un ingreso rechazado no avisa", async () => {
    servidor({ "POST /auth/login": [{ status: 401, cuerpo: { detail: { codigo: "credenciales_invalidas" } } }] });
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");

    expect(window.localStorage.getItem("marca-de-sesion")).toBeNull();
  });
});

describe("el aviso no llegó", () => {
  it("la pestaña dormida comprueba al volver a verse", async () => {
    servidor();
    await primeraPestana();
    act(() => mostrar("hidden"));
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    act(() => mostrar("visible"));

    await enPantalla("berta");
  });

  it("volver a verse sin cambios no suma pedidos", async () => {
    const api = servidor();
    await primeraPestana();
    const antes = api.llamadas.length;
    await act(async () => {
      mostrar("hidden");
      mostrar("visible");
      window.dispatchEvent(new Event("focus"));
    });

    expect(api.llamadas.length).toBe(antes);
  });

  it("borrar los datos del sitio no cuenta como aviso", async () => {
    const api = servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    await llegaElAviso();
    const preguntas = api.cuantas("GET /auth/sesion");
    window.localStorage.clear();
    await act(async () => {
      await guardar();
    });

    expect(api.cuantas("GET /auth/sesion")).toBe(preguntas);
  });

  it("lo primero que se intenta guardar no sale", async () => {
    const api = servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await act(async () => {
      expect(await guardar()).toBeInstanceOf(ErrorApi);
    });

    expect(api.cuantas("POST /turnos")).toBe(0);
    await enPantalla("berta");
  });

  it("sin `BroadcastChannel` avisa el almacenamiento", async () => {
    servidor();
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.salir();
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" }));
    });

    await enPantalla("anonima");
  });

  it("sin almacenamiento avisa el canal", async () => {
    servidor();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("bloqueado");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("bloqueado");
    });
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();

    await enPantalla("berta");
  });
});

type Otra = Awaited<ReturnType<typeof segundaPestana>>;
const AVISOS: [string, () => Promise<unknown>][] = [
  ["el canal", llegaElAviso],
  ["el almacenamiento", () => act(async () => void window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" })))],
];
const CAMBIOS: [string, (otra: Otra) => Promise<unknown>, string][] = [
  ["ingresa otra persona", (otra) => otra.ingresar("berta"), "berta"],
  ["sale", (otra) => otra.salir(), "anonima"],
];

describe("el aviso llega mientras se lee de quién es la sesión", () => {
  /** Retiene la lectura número `cual` de la sesión y deja pasar las demás. */
  function reteniendo(cual: number) {
    const lenta = retenida();
    let cargas = 0;
    const api = servidor({ "GET /auth/sesion": () => (++cargas === cual ? lenta.manejador() : sesion()) });
    return { api, lenta };
  }

  describe.each(AVISOS)("por %s", (_canal, avisar) => {
    it.each(CAMBIOS)("en la carga inicial, si %s, la respuesta anterior no se usa", async (_n, cambiar, queda) => {
      const { api, lenta } = reteniendo(1);
      render(
        <ProveedorSesion>
          <Pantalla />
        </ProveedorSesion>,
      );
      await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(1));
      const vieja = sesion();
      await cambiar(await segundaPestana());
      await avisar();
      await lenta.responder(vieja);

      await enPantalla(queda);
      expect(mostrados).not.toContain("ana");
      expect(api.cuantas("POST /turnos")).toBe(0);
    });

    it.each(CAMBIOS)("tras el ingreso propio, si %s, la respuesta anterior no se usa", async (_n, cambiar, queda) => {
      quien = null;
      const { api, lenta } = reteniendo(2);
      render(
        <ProveedorSesion>
          <Pantalla />
        </ProveedorSesion>,
      );
      await enPantalla("anonima");
      await act(async () => void (await login("ana@n.com", "clave")));
      let lectura: Promise<unknown> = Promise.resolve();
      act(() => void (lectura = recargar()));
      await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(2));
      const vieja = sesion();
      await cambiar(await segundaPestana());
      await avisar();
      await lenta.responder(vieja);
      await act(async () => void (await lectura));

      await enPantalla(queda);
      expect(mostrados).not.toContain("ana");
      expect(api.cuantas("POST /turnos")).toBe(0);
    });
  });

  it("aunque el aviso no llegue, la marca alcanza para descartar la respuesta", async () => {
    const { api, lenta } = reteniendo(1);
    render(
      <ProveedorSesion>
        <Pantalla />
      </ProveedorSesion>,
    );
    await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(1));
    const vieja = sesion();
    await (await segundaPestana()).ingresar("berta");
    await lenta.responder(vieja);

    await enPantalla("berta");
    expect(mostrados).not.toContain("ana");
  });

  it("una comprobación rechazada que quedó vieja se repite sola", async () => {
    const { lenta } = reteniendo(2);
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    faltaMfa = true;
    await llegaElAviso();
    await otra.verificar();
    await llegaElAviso();
    await lenta.responder(MFA);

    await enPantalla("berta");
  });
});

describe("a mitad del segundo factor propio", () => {
  it("si otra pestaña ingresó, el código no sale", async () => {
    quien = null;
    const api = servidor();
    render(
      <ProveedorSesion>
        <Pantalla />
      </ProveedorSesion>,
    );
    await enPantalla("anonima");
    await act(async () => void (await login("ana@n.com", "clave")));
    await (await segundaPestana()).ingresar("berta");
    await llegaElAviso();
    await act(async () => {
      await expect(verificarMfa("f", "123456")).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    });

    expect(api.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("sin otros avisos, el código sale, también si antes hubo uno", async () => {
    quien = null;
    const api = servidor();
    render(
      <ProveedorSesion>
        <Pantalla />
      </ProveedorSesion>,
    );
    await enPantalla("anonima");
    await (await segundaPestana()).salir();
    await llegaElAviso();
    await act(async () => void (await login("ana@n.com", "clave")));
    await act(async () => void (await verificarMfa("f", "123456")));

    expect(api.cuantas("POST /auth/mfa/verificar")).toBe(1);
  });
});

describe("cambiar la contraseña por el enlace en otra pestaña", () => {
  it("cierra la sesión también en esta", async () => {
    servidor({
      "POST /auth/recuperar/confirmar": () => {
        quien = null;
        return { cuerpo: { contrasena_cambiada: true, otras_sesiones_cerradas: true } };
      },
    });
    await primeraPestana();
    await (await segundaPestana()).fijarContrasena();
    await llegaElAviso();

    await enPantalla("anonima");
  });
});

describe("la invitación anotada cuando el cambio lo avisa otra pestaña", () => {
  it.each([
    ["sale", (otra: Awaited<ReturnType<typeof segundaPestana>>) => otra.salir(), "anonima"],
    ["ingresa otra persona", (otra: Awaited<ReturnType<typeof segundaPestana>>) => otra.ingresar("berta"), "berta"],
  ])("si %s, se olvida la de esta sesión pero no la anotada después sin sesión", async (_n, cambiar, queda) => {
    for (const [propia, esperada] of [
      [true, null],
      [false, OTRO_ID],
    ] as const) {
      quien = "ana";
      window.localStorage.clear();
      if (propia) recordarInvitacion(ID);
      servidor();
      const vista = await primeraPestana();
      const otra = await segundaPestana();
      await cambiar(otra);
      // La anota quien todavía no había ingresado, en la otra pestaña.
      if (!propia) recordarInvitacion(OTRO_ID);
      await llegaElAviso();
      await enPantalla(queda);

      expect(invitacionPendiente()).toBe(esperada);
      vista.unmount();
    }
  });
});
