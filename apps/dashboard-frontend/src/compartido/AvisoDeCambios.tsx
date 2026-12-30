import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { anotarCambios } from "./salidas";
import "./avisoDeCambios.css";

/**
 * Avisa antes de perder lo escrito: al tocar un enlace a otra pantalla del panel, al ir Atrás o Adelante, al cerrar
 * sesión o cambiar de negocio pregunta si seguir editando o salir; al cerrar o recargar la pestaña deja que pregunte
 * el navegador.
 */
export function AvisoDeCambios({ hayCambios }: { hayCambios: boolean }) {
  const { pathname } = useLocation();
  const navegar = useNavigate();
  // Lo que se hace si la persona elige salir; `null` mientras no se está preguntando.
  const [salida, setSalida] = useState<(() => void) | null>(null);

  useEffect(() => {
    if (!hayCambios) return;
    // En fase de captura: el enlace del enrutador ve el clic ya cancelado y no navega; el resto de sus efectos sigue.
    function alTocar(e: MouseEvent) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const enlace = (e.target as Element).closest<HTMLAnchorElement>("a[href]");
      if (enlace === null || enlace.target === "_blank") return;
      const url = new URL(enlace.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === pathname) return;
      e.preventDefault();
      setSalida(() => () => void navegar(url.pathname + url.search + url.hash));
    }
    function alCerrar(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = "";
    }
    const olvidar = anotarCambios((salir) => setSalida(() => salir));
    document.addEventListener("click", alTocar, true);
    window.addEventListener("beforeunload", alCerrar);
    return () => {
      olvidar();
      document.removeEventListener("click", alTocar, true);
      window.removeEventListener("beforeunload", alCerrar);
    };
  }, [hayCambios, pathname, navegar]);

  if (salida === null) return null;
  return (
    <HojaDePregunta
      seguir={() => setSalida(null)}
      salir={() => {
        setSalida(null);
        salida();
      }}
    />
  );
}

interface Pregunta {
  titulo?: string;
  /** El botón que hace lo que se pregunta. */
  confirmar?: string;
  /** El que no hace nada: también Escape y tocar el velo. */
  volver?: string;
  /** Mientras se espera al servidor no responde ni se cierra. */
  ocupado?: boolean;
  seguir: () => void;
  salir: () => void;
}

/**
 * Una pregunta de dos respuestas sobre lo que se está haciendo. Sin más datos es la de los cambios sin guardar:
 * "Seguir editando" primero y "Salir igual". Con `confirmar` y `volver` pregunta por otra acción, con la de confirmar
 * arriba y el foco en la de volver.
 */
export function HojaDePregunta({ titulo = "Tenés cambios sin guardar.", confirmar, volver, ocupado = false, seguir, salir }: Pregunta) {
  const id = useId();
  const caja = useRef<HTMLDivElement>(null);
  const botonVolver = useRef<HTMLButtonElement>(null);
  const botonSalir = useRef<HTMLButtonElement>(null);
  const esAccion = confirmar !== undefined;

  // El foco entra al abrir y vuelve a donde estaba al cerrar.
  useEffect(() => {
    const anterior = document.activeElement as HTMLElement | null;
    botonVolver.current?.focus();
    return () => anterior?.focus();
  }, []);

  // Sin botones que tomar, el foco queda en la pregunta y no en la página.
  useEffect(() => {
    if (ocupado) caja.current?.focus();
  }, [ocupado]);

  function alPulsar(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      // Que no lo atienda además la hoja que haya debajo.
      e.stopPropagation();
      if (!ocupado) seguir();
    } else if (e.key === "Tab") {
      // Hay dos botones: el foco va de uno al otro y no sale de la hoja.
      e.preventDefault();
      if (!ocupado) (document.activeElement === botonVolver.current ? botonSalir : botonVolver).current?.focus();
    }
  }

  const deVolver = (
    <button ref={botonVolver} type="button" className={`ui-boton ui-boton-${esAccion ? "secundario" : "primario"}`} disabled={ocupado} onClick={seguir}>
      {volver ?? "Seguir editando"}
    </button>
  );
  const deSalir = (
    <button ref={botonSalir} type="button" className={`ui-boton ui-boton-${esAccion ? "primario" : "secundario"}`} disabled={ocupado} onClick={salir}>
      {confirmar ?? "Salir igual"}
    </button>
  );

  return createPortal(
    <div className="aviso-cambios" onKeyDown={alPulsar}>
      <div className="aviso-cambios-velo" aria-hidden="true" onClick={ocupado ? undefined : seguir} />
      <div ref={caja} tabIndex={-1} className="aviso-cambios-hoja" role="alertdialog" aria-modal="true" aria-labelledby={id}>
        <h2 id={id}>{titulo}</h2>
        {esAccion ? deSalir : deVolver}
        {esAccion ? deVolver : deSalir}
      </div>
    </div>,
    document.body,
  );
}
