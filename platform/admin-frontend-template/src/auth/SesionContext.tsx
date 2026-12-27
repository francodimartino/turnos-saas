import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { registrarAlPerderSesion } from "../api/cliente";
import { cerrarSesion, esSinAcceso, obtenerSesion, type Sesion } from "../api/auth";

export type PasoMfa = { paso: "enrolar" } | { paso: "verificar"; factorId: string };

export type EstadoSesion =
  | { estado: "cargando" }
  | { estado: "anonima" }
  /** Hay sesión de Supabase pero la cuenta no es admin de la plataforma: nunca ve el panel. */
  | { estado: "sin_acceso" }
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

function estadoDeError(e: unknown): EstadoSesion {
  // 401 (sin sesión o refresh vencido), 403 por falta de MFA (aal1) o red caída: no hay sesión utilizable.
  return esSinAcceso(e) ? { estado: "sin_acceso" } : { estado: "anonima" };
}

export function ProveedorSesion({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<EstadoSesion>({ estado: "cargando" });
  const [pasoMfa, definirPaso] = useState<PasoMfa | null>(null);
  const [factorMfaId, recordarFactorMfa] = useState<string | null>(null);

  const definirPasoMfa = useCallback((paso: PasoMfa | null) => {
    if (paso?.paso === "verificar") recordarFactorMfa(paso.factorId);
    definirPaso(paso);
  }, []);

  /** Guarda la sesión y, si el backend trae el factor TOTP, lo recuerda (así sobrevive a recargar la página). */
  const aplicarSesion = useCallback((sesion: Sesion) => {
    if (sesion.factorMfaId !== null) recordarFactorMfa(sesion.factorMfaId);
    setEstado({ estado: "activa", sesion });
  }, []);

  const recargar = useCallback(async (): Promise<Sesion | null> => {
    try {
      const sesion = await obtenerSesion();
      aplicarSesion(sesion);
      return sesion;
    } catch (e) {
      setEstado(estadoDeError(e));
      return null;
    }
  }, [aplicarSesion]);

  useEffect(() => {
    // Carga inicial: el estado se actualiza cuando responde el backend (en el callback, no dentro del efecto).
    let vigente = true;
    obtenerSesion().then(
      (sesion) => vigente && aplicarSesion(sesion),
      (e: unknown) => vigente && setEstado(estadoDeError(e)),
    );
    return () => {
      vigente = false;
    };
  }, [aplicarSesion]);

  useEffect(
    // Si el refresh falla en cualquier petición, la sesión se da por perdida y RutaProtegida lleva al login.
    () =>
      registrarAlPerderSesion(() => {
        recordarFactorMfa(null);
        setEstado({ estado: "anonima" });
      }),
    [],
  );

  const salir = useCallback(async () => {
    try {
      await cerrarSesion();
    } finally {
      definirPaso(null);
      recordarFactorMfa(null);
      setEstado({ estado: "anonima" });
    }
  }, []);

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
