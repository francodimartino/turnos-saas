import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ErrorApi } from "../api/cliente";
import { verMisTurnos } from "../api/turnos";
import { GENERICO } from "./mensajesDeError";
import { resultadoIncierto } from "./turnos";
import { Boton } from "./ui/Boton";

export const SEGUIMOS_SIN_CONEXION = "Seguimos sin conexión. Probá de nuevo en un rato.";

/** Por qué no se pudo ver cómo quedó: sin respuesta utilizable se dice que sigue sin conexión; si el servidor explicó otra cosa, `otro`. */
export function motivoDeNoVer(e: unknown, otro: string = GENERICO): string {
  return resultadoIncierto(e) ? SEGUIMOS_SIN_CONEXION : otro;
}

/** Con qué se entra a "Mis turnos" desde acá: el foco va al título, porque el botón que se tocó ya no existe. */
export interface EstadoAlVerMisTurnos {
  enfocarTitulo: true;
}

/** "Ver cómo quedó" para las pantallas que no son "Mis turnos": lleva ahí cuando hay conexión (sin sesión, ahí se ingresa). */
export function useVerEnMisTurnos(slug: string) {
  const navegar = useNavigate();
  return async (senal: AbortSignal): Promise<string | null> => {
    try {
      await verMisTurnos(slug, senal);
    } catch (e) {
      if (!(e instanceof ErrorApi && e.estado === 401)) return motivoDeNoVer(e);
    }
    if (!senal.aborted) navegar(`/${slug}/mis-turnos`, { state: { enfocarTitulo: true } satisfies EstadoAlVerMisTurnos });
    return null;
  };
}

interface Props {
  /** Lo que no se sabe si quedó guardado. */
  que: "turno" | "cambio" | "baja";
  /** Muestra el estado real. Devuelve por qué no se pudo, o `null` si ya está a la vista. */
  onVer: (senal: AbortSignal) => Promise<string | null>;
  /** `reserva`: las pantallas con el color del negocio. `panel`: las de papel y las hojas. */
  estilo: "reserva" | "panel";
}

const TITULOS = {
  turno: "No sabemos si tu turno quedó guardado.",
  cambio: "No sabemos si tu cambio quedó guardado.",
  baja: "No sabemos si tu baja quedó guardada.",
};

/**
 * No se sabe si un pedido se hizo (se cortó la conexión o el servidor falló a mitad de camino): no se ofrece repetirlo, solo
 * ver cómo quedó.
 */
export function NoSabemos({ que, onVer, estilo }: Props) {
  const [viendo, setViendo] = useState(false);
  const [motivo, setMotivo] = useState<string | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const control = useRef<AbortController | null>(null);
  const enCurso = useRef(false);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    titulo.current?.focus();
    return () => c.abort();
  }, []);

  const ver = async () => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    // El botón queda deshabilitado mientras se espera: el foco no se cae a la página.
    titulo.current?.focus();
    setViendo(true);
    setMotivo(null);
    const porque = await onVer(senal);
    enCurso.current = false;
    if (senal.aborted) return;
    setViendo(false);
    setMotivo(porque);
  };

  const reserva = estilo === "reserva";
  const Titulo = reserva ? "h2" : "h3";
  const texto = viendo ? "Revisando…" : "Ver cómo quedó";
  return (
    <div className="no-sabemos">
      <Titulo ref={titulo} tabIndex={-1} className={reserva ? "reserva-titulo" : undefined}>
        {TITULOS[que]}
      </Titulo>
      <p className={reserva ? "reserva-texto" : undefined}>Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.</p>
      {motivo !== null && (
        <p role="alert" className="mensaje-error">
          {motivo}
        </p>
      )}
      {reserva ? (
        <button type="button" className="reserva-principal" disabled={viendo} onClick={() => void ver()}>
          {texto}
        </button>
      ) : (
        <Boton disabled={viendo} onClick={() => void ver()}>
          {texto}
        </Boton>
      )}
    </div>
  );
}
