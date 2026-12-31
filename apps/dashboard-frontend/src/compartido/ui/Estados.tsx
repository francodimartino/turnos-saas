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
const DEMORA_ESQUELETO_MS = 300;

interface PropsDeEsqueleto {
  /** La forma de lo que se está cargando. */
  className?: string;
  etiqueta?: string;
  /** Puede recibir el foco; con `tomarFoco` lo toma al aparecer (quien reintentó se queda en la pantalla). */
  enfocable?: boolean;
  tomarFoco?: boolean;
  /** Los bloques ya se demoran desde la hoja de estilos: se dibujan enseguida. */
  demoraEnCss?: boolean;
  /** Los bloques traen su propio aviso a lectores: el de acá dura solo hasta que aparecen. */
  avisoPropio?: boolean;
  /** Los bloques, sin giradores. */
  children: ReactNode;
}

/** La envoltura de todo lo que está cargando: ocupada, con su aviso a lectores y los bloques demorados. */
export function Esqueleto({ className, etiqueta = "Cargando…", enfocable = false, tomarFoco = false, demoraEnCss = false, avisoPropio = false, children }: PropsDeEsqueleto) {
  const caja = useRef<HTMLDivElement>(null);
  const [tarda, setTarda] = useState(false);
  useEffect(() => {
    const reloj = window.setTimeout(() => setTarda(true), DEMORA_ESQUELETO_MS);
    return () => window.clearTimeout(reloj);
  }, []);
  useEffect(() => {
    if (tomarFoco) caja.current?.focus();
  }, [tomarFoco]);
  const visible = demoraEnCss || tarda;
  return (
    <div ref={caja} className={className} role={avisoPropio ? undefined : "status"} aria-busy="true" tabIndex={enfocable ? -1 : undefined}>
      {!(avisoPropio && visible) && (
        <span className="ui-solo-lectores" role={avisoPropio ? "status" : undefined}>
          {etiqueta}
        </span>
      )}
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
