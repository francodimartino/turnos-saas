import { useEffect, useRef, useState, type KeyboardEvent } from "react";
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
    <Dialogo
      seguir={() => setSalida(null)}
      salir={() => {
        setSalida(null);
        salida();
      }}
    />
  );
}

function Dialogo({ seguir, salir }: { seguir: () => void; salir: () => void }) {
  const primero = useRef<HTMLButtonElement>(null);
  const ultimo = useRef<HTMLButtonElement>(null);

  // El foco entra al abrir y vuelve a donde estaba al cerrar.
  useEffect(() => {
    const anterior = document.activeElement as HTMLElement | null;
    primero.current?.focus();
    return () => anterior?.focus();
  }, []);

  function alPulsar(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      seguir();
    } else if (e.key === "Tab") {
      // Hay dos botones: el foco va de uno al otro y no sale de la hoja.
      e.preventDefault();
      (document.activeElement === primero.current ? ultimo : primero).current?.focus();
    }
  }

  return createPortal(
    <div className="aviso-cambios" onKeyDown={alPulsar}>
      <div className="aviso-cambios-velo" aria-hidden="true" onClick={seguir} />
      <div className="aviso-cambios-hoja" role="alertdialog" aria-modal="true" aria-labelledby="aviso-cambios-titulo">
        <h2 id="aviso-cambios-titulo">Tenés cambios sin guardar.</h2>
        <button ref={primero} type="button" className="ui-boton ui-boton-primario" onClick={seguir}>
          Seguir editando
        </button>
        <button ref={ultimo} type="button" className="ui-boton ui-boton-secundario" onClick={salir}>
          Salir igual
        </button>
      </div>
    </div>,
    document.body,
  );
}
