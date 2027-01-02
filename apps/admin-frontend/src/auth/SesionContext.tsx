import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { contarSesiones, escucharOtrasPestanas, registrarAlDudar, ErrorApi, registrarAlCambiarDePersona, registrarAlIngresarOtra, olvidarUltimaPersona, registrarAlPerderSesion } from "../api/cliente";
import { cerrarSesion, esSinAcceso, obtenerSesion, type Sesion } from "../api/auth";

export type PasoMfa = { paso: "enrolar" } | { paso: "verificar"; factorId: string };

export type EstadoSesion =
  | { estado: "cargando" }
  | { estado: "anonima" }
  /** Hay sesión de Supabase pero la cuenta no es admin de la plataforma: nunca ve el panel. */
  | { estado: "sin_acceso" }
  /** El servidor respondió 429: no se sabe quién es, y no es lo mismo que no haber ingresado. */
  | { estado: "limitada" }
  | { estado: "activa"; sesion: Sesion };

interface ValorSesion {
  estado: EstadoSesion;
  /** Paso de MFA pendiente tras el login (solo en memoria). */
  pasoMfa: PasoMfa | null;
  definirPasoMfa: (paso: PasoMfa | null) => void;
  /** Factor TOTP de la cuenta (lo trae `/auth/sesion` al cargar o recargar): sirve para verificar un código en las acciones críticas. */
  factorMfaId: string | null;
  recordarFactorMfa: (factorId: string) => void;
  /** Vuelve a consultar al backend quién es el usuario. Devuelve la sesión o null si no hay una válida. */
  recargar: () => Promise<Sesion | null>;
  salir: () => Promise<void>;
}

const Contexto = createContext<ValorSesion | null>(null);

/** Un 429 no cierra lo que está abierto; sin sesión cargada, se avisa y se deja reintentar. */
function trasElError(e: unknown): (antes: EstadoSesion) => EstadoSesion {
  if (e instanceof ErrorApi && e.estado === 429) return (antes) => (antes.estado === "activa" ? antes : { estado: "limitada" });
  return () => estadoDeError(e);
}

function estadoDeError(e: unknown): EstadoSesion {
  // 401 (sin sesión o refresh vencido), 403 por falta de MFA (aal1) o red caída: no hay sesión utilizable.
  return esSinAcceso(e) ? { estado: "sin_acceso" } : { estado: "anonima" };
}

export function ProveedorSesion({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<EstadoSesion>({ estado: "cargando" });
  /** El estado recién aplicado: quien recibe un aviso lo lee antes de que React vuelva a pintar y a correr efectos. */
  const estadoAplicado = useRef<EstadoSesion["estado"]>("cargando");
  const definirEstado = useCallback((nuevo: EstadoSesion) => {
    estadoAplicado.current = nuevo.estado;
    setEstado(nuevo);
  }, []);
  const aplicarError = useCallback((e: unknown) => {
    // Un 429 deja la sesión abierta o avisa del tope: nunca queda en acceso denegado.
    if (e instanceof ErrorApi && e.estado === 429) {
      if (estadoAplicado.current !== "activa") estadoAplicado.current = "limitada";
    } else estadoAplicado.current = estadoDeError(e).estado;
    setEstado(trasElError(e));
  }, []);
  const [pasoMfa, definirPaso] = useState<PasoMfa | null>(null);
  const [factorMfaId, recordarFactorMfa] = useState<string | null>(null);
  /** Hay un segundo factor a medias: se sabe en el momento, antes de que React vuelva a pintar. */
  const mfaAMedias = useRef(false);

  const definirPasoMfa = useCallback((paso: PasoMfa | null) => {
    if (paso?.paso === "verificar") recordarFactorMfa(paso.factorId);
    mfaAMedias.current = paso !== null;
    definirPaso(paso);
  }, []);

  /** Guarda la sesión y, si el backend trae el factor TOTP, lo recuerda (así sobrevive a recargar la página). */
  const aplicarSesion = useCallback((sesion: Sesion) => {
    if (sesion.factorMfaId !== null) recordarFactorMfa(sesion.factorMfaId);
    definirEstado({ estado: "activa", sesion });
  }, [definirEstado]);

  const recargar = useCallback(async (): Promise<Sesion | null> => {
    const alEmpezar = contarSesiones();
    try {
      const sesion = await obtenerSesion();
      if (contarSesiones() !== alEmpezar) return null;
      aplicarSesion(sesion);
      return sesion;
    } catch (e) {
      // Con otra sesión en el medio, este error no dice nada de la de ahora.
      if (contarSesiones() === alEmpezar) aplicarError(e);
      return null;
    }
  }, [aplicarSesion, aplicarError]);

  useEffect(() => {
    // Carga inicial: el estado se actualiza cuando responde el backend (en el callback, no dentro del efecto).
    let vigente = true;
    const alEmpezar = contarSesiones();
    const sigue = () => vigente && contarSesiones() === alEmpezar;
    obtenerSesion().then(
      (sesion) => sigue() && aplicarSesion(sesion),
      (e: unknown) => sigue() && aplicarError(e),
    );
    return () => {
      vigente = false;
    };
  }, [aplicarSesion, aplicarError]);

  /** Lo único que se limpia al terminar una sesión, haya salido la persona o haya vencido. */
  const limpiarSesion = useCallback(() => {
    olvidarUltimaPersona();
    mfaAMedias.current = false;
    definirPaso(null);
    recordarFactorMfa(null);
    definirEstado({ estado: "anonima" });
  }, [definirEstado]);

  // Si el refresh falla en cualquier petición, la sesión se da por perdida y RutaProtegida lleva al login.
  useEffect(() => registrarAlPerderSesion(limpiarSesion), [limpiarSesion]);

  // Ingresó otra persona en otra pestaña: no queda nada de la anterior y se carga la sesión que hay ahora.
  useEffect(
    () =>
      registrarAlCambiarDePersona(() => {
        limpiarSesion();
        definirEstado({ estado: "cargando" });
        void recargar();
      }),
    [limpiarSesion, recargar, definirEstado],
  );

  // Ingresó otra persona sin que la anterior saliera: su factor no es el de quien ingresa.
  useEffect(() => registrarAlIngresarOtra(() => recordarFactorMfa(null)), []);

  useEffect(
    // Llegó un aviso sin persona leída con qué comparar. Con el segundo factor a medias no queda a la vista nada de una
    // cuenta que quizá ya no es la de las cookies: se vuelve al ingreso (y con la pantalla se va la clave del alta). Sin
    // acceso, se vuelve a leer la sesión: su «Cerrar sesión» cerraría la de quien haya ingresado después.
    () =>
      registrarAlDudar(() => {
        if (mfaAMedias.current) limpiarSesion();
        else if (estadoAplicado.current === "sin_acceso") {
          limpiarSesion();
          definirEstado({ estado: "cargando" });
          void recargar();
        }
      }),
    [definirEstado, limpiarSesion, recargar],
  );

  useEffect(() => escucharOtrasPestanas(), []);

  const salir = useCallback(async () => {
    try {
      await cerrarSesion();
    } finally {
      limpiarSesion();
    }
  }, [limpiarSesion]);

  const valor = useMemo(
    () => ({ estado, pasoMfa, definirPasoMfa, factorMfaId, recordarFactorMfa, recargar, salir }),
    [estado, pasoMfa, definirPasoMfa, factorMfaId, recargar, salir],
  );
  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

export function useSesion(): ValorSesion {
  const v = useContext(Contexto);
  if (!v) throw new Error("useSesion fuera de ProveedorSesion");
  return v;
}
