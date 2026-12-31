import { useEffect, useRef, useState, type ReactNode } from "react";
import { Boton } from "./Boton";

/** No hay nada que mostrar: se explica qué va a aparecer y, si se puede, se ofrece la acción. */
export function EstadoVacio({ titulo, children, accion }: { titulo: string; children?: ReactNode; accion?: ReactNode }) {
  return (
    <div className="ui-estado ui-estado-vacio">
      <p className="ui-estado-titulo">{titulo}</p>
      {children && <p>{children}</p>}
      {accion}
    </div>
  );
}

export function EstadoCargando({ mensaje = "Cargando…" }: { mensaje?: string }) {
  return (
    <div className="ui-estado ui-estado-cargando" role="status">
      <p>{mensaje}</p>
      <span className="ui-barra" aria-hidden="true" />
      <span className="ui-barra" aria-hidden="true" />
      <span className="ui-barra" aria-hidden="true" />
    </div>
  );
}

export function EstadoError({ mensaje, alReintentar }: { mensaje: string; alReintentar?: () => void }) {
  return (
    <div className="ui-estado ui-estado-error">
      <p role="alert">{mensaje}</p>
      {alReintentar && (
        <Boton variante="secundario" onClick={alReintentar}>
          Reintentar
        </Boton>
      )}
    </div>
  );
}

/** Demora antes de dibujar los bloques de carga: una respuesta rápida no llega a parpadear. */
export const DEMORA_ESQUELETO_MS = 300;

export function useTrasUnMomento(): boolean {
  const [tarda, setTarda] = useState(false);
  useEffect(() => {
    const reloj = window.setTimeout(() => setTarda(true), DEMORA_ESQUELETO_MS);
    return () => window.clearTimeout(reloj);
  }, []);
  return tarda;
}

interface PropsDeEsqueleto {
  /** La forma de lo que se está cargando. */
  className: string;
  etiqueta?: string;
  /** Puede recibir el foco; con `tomarFoco` lo toma al aparecer (quien reintentó se queda en la pantalla). */
  enfocable?: boolean;
  tomarFoco?: boolean;
  /** Los bloques, sin giradores. */
  children: ReactNode;
}

export function Esqueleto({ className, etiqueta = "Cargando…", enfocable = false, tomarFoco = false, children }: PropsDeEsqueleto) {
  const caja = useRef<HTMLDivElement>(null);
  const visible = useTrasUnMomento();
  useEffect(() => {
    if (tomarFoco) caja.current?.focus();
  }, [tomarFoco]);
  return (
    <div ref={caja} className={className} role="status" aria-busy="true" tabIndex={enfocable ? -1 : undefined}>
      <span className="ui-solo-lectores">{etiqueta}</span>
      {visible && children}
    </div>
  );
}

interface PropsDeFallo {
  mensaje: ReactNode;
  /** El botón para reintentar. */
  accion: ReactNode;
  className?: string;
  claseTitulo?: string | undefined;
  /** El título es el de la pantalla (`h1`) cuando no hay nada más en ella. */
  titulo?: "p" | "h1";
  /** Qué lee el lector de pantalla apenas aparece. */
  alerta?: "todo" | "mensaje";
}

export function AlgoSeTrabo({ mensaje, accion, className = "ui-estado ui-estado-error", claseTitulo = "ui-estado-titulo", titulo: Titulo = "p", alerta = "todo" }: PropsDeFallo) {
  const encabezado = <Titulo className={claseTitulo || undefined}>Algo se trabó.</Titulo>;
  return (
    <div className={className}>
      {alerta === "todo" ? (
        <div role="alert">
          {encabezado}
          <p>{mensaje}</p>
        </div>
      ) : (
        <>
          {encabezado}
          <p role="alert">{mensaje}</p>
        </>
      )}
      {accion}
    </div>
  );
}
