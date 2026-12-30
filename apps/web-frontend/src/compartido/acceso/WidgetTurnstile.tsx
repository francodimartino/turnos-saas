import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Widget de Cloudflare Turnstile, opcional: sin `VITE_TURNSTILE_SITE_KEY` no se carga ningún script ni se envía
 * ningún token (el backend tampoco lo exige si no tiene `TURNSTILE_SECRET_KEY`). La site key es pública por diseño.
 *
 * Es la misma pieza que usan el dashboard y el admin (no hay paquete compartido entre apps: se copia), sin sus textos de
 * error de login. Acá la usa una sola pantalla, por eso vive junto a ella.
 */

const URL_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

interface OpcionesRender {
  sitekey: string;
  action: string;
  callback: (token: string) => void;
  "expired-callback": () => void;
  "refresh-expired": "auto" | "manual" | "never";
  "error-callback": () => void;
  theme?: "light";
  size?: "flexible" | "compact";
}

interface ApiTurnstile {
  render: (contenedor: HTMLElement, opciones: OpcionesRender) => string;
  reset: (id: string) => void;
  remove: (id: string) => void;
}

declare global {
  interface Window {
    turnstile?: ApiTurnstile;
  }
}

/** Se lee en cada uso (no al cargar el módulo) para que los tests puedan cambiarla. */
export function siteKeyTurnstile(): string {
  return (import.meta.env.VITE_TURNSTILE_SITE_KEY ?? "").trim();
}

let promesaScript: Promise<ApiTurnstile> | null = null;

function cargarScript(): Promise<ApiTurnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  promesaScript ??= new Promise<ApiTurnstile>((resolver, rechazar) => {
    const s = document.createElement("script");
    s.src = URL_SCRIPT;
    s.async = true;
    s.onload = () => (window.turnstile ? resolver(window.turnstile) : rechazar(new Error("turnstile ausente")));
    s.onerror = () => {
      promesaScript = null;
      s.remove();
      rechazar(new Error("no se pudo cargar turnstile"));
    };
    document.head.appendChild(s);
  });
  return promesaScript;
}

/**
 * Qué pasó con un intento de envío, para saber si el token se gastó:
 * - `enviado`: salió y se aceptó (el token se consumió).
 * - `sin_enviar`: la validación local lo frenó antes de salir; el token sigue vigente y se conserva.
 * - `rechazado`: salió al servidor y no prosperó; el token se consumió y hace falta uno nuevo.
 */
export type ResultadoDeEnvio = "enviado" | "sin_enviar" | "rechazado";

/** Cuántas veces seguidas se reinicia solo el widget ante un error antes de pedirle a la persona que recargue. */
const REINTENTOS_ANTE_ERROR = 1;

interface EstadoTurnstile {
  /** Hay site key: hay que mostrar el widget y esperar el token. */
  activo: boolean;
  /** Token vigente, o null si todavía no se resolvió el desafío (o venció). */
  token: string | null;
  /** Pide un desafío nuevo (el token es de un solo uso: hay que reiniciar tras un intento que salió al servidor). */
  reiniciar: () => void;
  /** Aplica el resultado de un envío: solo reinicia si el token se gastó (`rechazado`); una validación local fallida lo conserva. */
  tras: (resultado: ResultadoDeEnvio) => void;
  /** Pieza visual a incluir en el formulario (null si no está activo). */
  widget: ReactNode;
}

/** Ancho mínimo del widget `flexible`; en un contenedor más angosto va el `compact`. */
const ANCHO_MINIMO_FLEXIBLE = 300;

/**
 * `accion` identifica el formulario (`pedir_codigo`, `denunciar`): el backend exige la misma que devuelve Cloudflare.
 *
 * Con `mensajeDeFalla` (la reserva), una verificación que falla o vence muestra ese texto y reinicia el widget, que ocupa
 * todo el ancho en tema claro.
 */
export function useTurnstile(accion: string, mensajeDeFalla?: string): EstadoTurnstile {
  const siteKey = siteKeyTurnstile();
  const activo = siteKey !== "";
  const contenedor = useRef<HTMLDivElement | null>(null);
  const idWidget = useRef<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const erroresSeguidos = useRef(0);

  useEffect(() => {
    if (!activo) return;
    let cancelado = false;
    cargarScript().then(
      (api) => {
        if (cancelado || !contenedor.current) return;
        const ancho = contenedor.current.clientWidth;
        idWidget.current = api.render(contenedor.current, {
          ...(mensajeDeFalla === undefined
            ? {}
            : { theme: "light" as const, size: ancho > 0 && ancho < ANCHO_MINIMO_FLEXIBLE ? ("compact" as const) : ("flexible" as const) }),
          sitekey: siteKey,
          action: accion,
          "refresh-expired": "auto",
          callback: (t) => {
            erroresSeguidos.current = 0;
            setToken(t);
            setFalla(null);
          },
          // Un token vencido se renueva solo (`refresh-expired`): hasta que llega el nuevo no hay token que enviar.
          "expired-callback": () => {
            setToken(null);
            if (mensajeDeFalla === undefined) return;
            setFalla(mensajeDeFalla);
            if (idWidget.current !== null) window.turnstile?.reset(idWidget.current);
          },
          "error-callback": () => {
            setToken(null);
            if (mensajeDeFalla !== undefined) setFalla(mensajeDeFalla);
            if (erroresSeguidos.current < REINTENTOS_ANTE_ERROR && idWidget.current !== null) {
              erroresSeguidos.current += 1;
              window.turnstile?.reset(idWidget.current);
              return;
            }
            setFalla(mensajeDeFalla ?? "No se pudo completar la verificación anti-bots. Recargá la página e intentá de nuevo.");
          },
        });
      },
      () => {
        if (!cancelado) setFalla("No se pudo cargar la verificación anti-bots. Revisá tu conexión y recargá la página.");
      },
    );
    return () => {
      cancelado = true;
      if (idWidget.current !== null) window.turnstile?.remove(idWidget.current);
      idWidget.current = null;
    };
  }, [activo, siteKey, accion, mensajeDeFalla]);

  const reiniciar = useCallback(() => {
    setToken(null);
    if (idWidget.current !== null) window.turnstile?.reset(idWidget.current);
  }, []);

  const tras = useCallback(
    (resultado: ResultadoDeEnvio) => {
      if (resultado === "rechazado") reiniciar();
    },
    [reiniciar],
  );

  return {
    activo,
    token,
    reiniciar,
    tras,
    widget: activo ? (
      <div className="turnstile">
        <div ref={contenedor} data-testid="turnstile" />
        {falla && <p role="alert">{falla}</p>}
      </div>
    ) : null,
  };
}
