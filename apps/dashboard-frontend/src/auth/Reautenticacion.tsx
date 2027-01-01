import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { verificarMfa } from "../api/auth";
import { contarSesiones, ErrorApi } from "../api/cliente";
import { contarCambiosDeNegocio } from "../api/negocioActivo";
import { mensajeDeError } from "../compartido/WidgetTurnstile";
import { useSesion } from "./SesionContext";

/** Código con el que el backend exige un TOTP reciente antes de una acción crítica (403). */
export const CODIGO_REAUTENTICACION = "reautenticacion_requerida";

/** La persona cerró el diálogo del código: la acción no se ejecutó y no hay nada que mostrar como error. */
export class AccionCancelada extends Error {
  constructor() {
    super("Acción cancelada");
    this.name = "AccionCancelada";
  }
}

export function esAccionCancelada(e: unknown): e is AccionCancelada {
  return e instanceof AccionCancelada;
}

function pideReautenticacion(e: unknown): boolean {
  return e instanceof ErrorApi && e.estado === 403 && e.codigo === CODIGO_REAUTENTICACION;
}

type ConReautenticacion = <T>(accion: () => Promise<T>) => Promise<T>;

const Contexto = createContext<ConReautenticacion | null>(null);

interface Pedido {
  promesa: Promise<void>;
  resolver: () => void;
  rechazar: (e: unknown) => void;
}

/**
 * Provee `useReautenticar`: ejecuta una acción crítica y, si el backend responde 403 `reautenticacion_requerida`,
 * pide un código TOTP en un diálogo, lo verifica y reintenta la acción **una sola vez**. Si la persona cancela, la
 * acción no se repite y la promesa se rechaza con `AccionCancelada`. El código solo vive en el estado del diálogo
 * mientras se escribe: nunca se guarda.
 */
export function ProveedorReautenticacion({ children }: { children: ReactNode }) {
  const [abierto, setAbierto] = useState(false);
  const pedido = useRef<Pedido | null>(null);
  const { estado } = useSesion();
  // También se cancela al cambiar de negocio: el pedido abierto era del anterior.
  const sesionPerdida = estado.estado !== "activa";
  const sesionPerdidaRef = useRef(sesionPerdida);

  const pedirCodigo = useCallback((): Promise<void> => {
    // Sin sesión activa no se abre el diálogo: taparía el ingreso y la acción ya no tiene sentido.
    if (sesionPerdidaRef.current) return Promise.reject(new AccionCancelada());
    // Varias acciones que fallan a la vez comparten un único diálogo.
    if (pedido.current) return pedido.current.promesa;
    let resolver: () => void = () => undefined;
    let rechazar: (e: unknown) => void = () => undefined;
    const promesa = new Promise<void>((res, rej) => {
      resolver = res;
      rechazar = rej;
    });
    pedido.current = { promesa, resolver, rechazar };
    setAbierto(true);
    return promesa;
  }, []);

  const cerrar = useCallback((verificado: boolean) => {
    const actual = pedido.current;
    pedido.current = null;
    setAbierto(false);
    if (!actual) return;
    if (verificado) actual.resolver();
    else actual.rechazar(new AccionCancelada());
  }, []);

  // Si la sesión deja de estar activa (cerrar sesión, refresh fallido) el pedido abierto se cancela: el fondo del
  // diálogo taparía el ingreso. La ref permite saber el estado actual aunque la acción haya empezado antes.
  // Tiene que ser un efecto de layout (corre dentro del mismo commit): con uno diferido, una verificación que
  // respondía justo en ese hueco repetía la acción ya sin sesión, y el rechazo llegaba con el diálogo aún en pantalla.
  useLayoutEffect(() => {
    sesionPerdidaRef.current = sesionPerdida;
    if (sesionPerdida && pedido.current) cerrar(false);
  }, [sesionPerdida, cerrar]);

  const conReautenticacion = useCallback<ConReautenticacion>(
    async (accion) => {
      const sesionAlEmpezar = contarSesiones();
      const negocioAlEmpezar = contarCambiosDeNegocio();
      try {
        return await accion();
      } catch (e) {
        if (!pideReautenticacion(e)) throw e;
      }
      // La acción es de quien la pidió, en ese negocio: con otra sesión u otro negocio no se pide el código ni se repite.
      const cambio = () => contarSesiones() !== sesionAlEmpezar || contarCambiosDeNegocio() !== negocioAlEmpezar;
      if (cambio()) throw new AccionCancelada();
      await pedirCodigo();
      // La sesión pudo cambiar mientras se verificaba el código, antes de que la pantalla llegue a reflejarlo.
      if (cambio()) throw new AccionCancelada();
      return await accion();
    },
    [pedirCodigo],
  );

  return (
    <Contexto.Provider value={conReautenticacion}>
      {children}
      {abierto && <DialogoCodigo alVerificar={() => cerrar(true)} alCancelar={() => cerrar(false)} />}
    </Contexto.Provider>
  );
}

export function useReautenticar(): ConReautenticacion {
  const v = useContext(Contexto);
  if (!v) throw new Error("useReautenticar fuera de ProveedorReautenticacion");
  return v;
}

const FOCALIZABLES = "button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex='-1'])";

function DialogoCodigo({ alVerificar, alCancelar }: { alVerificar: () => void; alCancelar: () => void }) {
  const { factorMfaId, salir } = useSesion();
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [vencida, setVencida] = useState(false);
  const enCurso = useRef(false);
  const caja = useRef<HTMLDivElement>(null);
  const campo = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const previo = document.activeElement;
    (campo.current ?? caja.current)?.focus();
    return () => {
      if (previo instanceof HTMLElement) previo.focus();
    };
  }, []);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    // Un segundo envío mientras el primero sigue en curso no sale (el estado tarda un render en reflejarse).
    if (enCurso.current || factorMfaId === null) return;
    if (!/^\d{6}$/.test(codigo)) {
      setError("El código tiene 6 dígitos.");
      return;
    }
    enCurso.current = true;
    setError(null);
    setEnviando(true);
    try {
      await verificarMfa(factorMfaId, codigo);
      setCodigo("");
      alVerificar();
    } catch (err) {
      // Solo `no_autenticado` es la sesión vencida (hay que volver a ingresar); cualquier otro error queda en el formulario.
      if (err instanceof ErrorApi && err.estado === 401 && err.codigo === "no_autenticado") setVencida(true);
      else setError(mensajeDeError(err, "No se pudo verificar el código"));
      setCodigo("");
      enCurso.current = false;
      setEnviando(false);
      campo.current?.focus();
    }
  }

  function alTeclear(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape" && !enviando) {
      e.stopPropagation();
      alCancelar();
      return;
    }
    if (e.key !== "Tab" || !caja.current) return;
    const items = Array.from(caja.current.querySelectorAll<HTMLElement>(FOCALIZABLES));
    const primero = items[0];
    const ultimo = items[items.length - 1];
    if (!primero || !ultimo) return;
    if (e.shiftKey && document.activeElement === primero) {
      e.preventDefault();
      ultimo.focus();
    } else if (!e.shiftKey && document.activeElement === ultimo) {
      e.preventDefault();
      primero.focus();
    }
  }

  return (
    <div className="dialogo-fondo">
      <div
        ref={caja}
        role="dialog"
        aria-modal="true"
        aria-labelledby="titulo-reautenticacion"
        aria-describedby="detalle-reautenticacion"
        className="dialogo"
        tabIndex={-1}
        onKeyDown={alTeclear}
      >
        <h2 id="titulo-reautenticacion">Confirmá tu identidad</h2>
        <p id="detalle-reautenticacion">
          Por seguridad, necesitamos confirmar que sos vos. Escribí el código de 6 dígitos de tu app autenticadora para continuar.
        </p>
        {factorMfaId === null || vencida ? (
          <>
            <p role="alert">
              {vencida
                ? "La sesión venció. Cerrá sesión y volvé a ingresar para poder hacer esta acción."
                : "Tu cuenta no tiene un código de verificación disponible. Si ya lo activaste, recargá la página. Cerrá sesión y volvé a ingresar si el problema sigue."}
            </p>
            <div className="acciones">
              <button type="button" onClick={() => void salir()}>
                Cerrar sesión
              </button>
              <button type="button" onClick={alCancelar}>
                Cancelar
              </button>
            </div>
          </>
        ) : (
          <form onSubmit={(e) => void enviar(e)}>
            <label>
              Código de 6 dígitos
              <input
                ref={campo}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={codigo}
                disabled={enviando}
                aria-invalid={error !== null}
                aria-describedby={error ? "error-reautenticacion" : undefined}
                onChange={(e) => setCodigo(e.target.value.trim())}
              />
            </label>
            {error && (
              <p id="error-reautenticacion" role="alert">
                {error}
              </p>
            )}
            <div className="acciones">
              <button type="submit" disabled={enviando}>
                {enviando ? "Verificando…" : "Verificar y continuar"}
              </button>
              <button type="button" disabled={enviando} onClick={alCancelar}>
                Cancelar
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
