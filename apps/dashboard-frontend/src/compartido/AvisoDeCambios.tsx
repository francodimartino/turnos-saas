import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { anotarCambios, anotarPreguntaAlCerrar } from "./salidas";
import { useTituloAjustado } from "./ui/useTituloAjustado";
import "./avisoDeCambios.css";

interface PropsAviso {
  hayCambios: boolean;
  propia?: PreguntaPropia | undefined;
  /** Decide qué pasa al cerrar lo que contiene lo escrito: `cerrar`, esperar o `preguntar`. */
  antesDeCerrar?: (cerrar: () => void, preguntar: (salir: () => void) => void) => void;
}

/**
 * Avisa antes de perder lo escrito: al tocar un enlace a otra pantalla del panel, al ir Atrás o Adelante, al cerrar
 * sesión o cambiar de negocio pregunta si seguir editando o salir; al cerrar o recargar la pestaña deja que pregunte
 * el navegador. Con `alSalir` pregunta con las palabras dadas, y además cuando se cierra lo que contiene lo escrito
 * (`pedirCierre`).
 */
export function AvisoDeCambios({ hayCambios, propia, antesDeCerrar }: PropsAviso) {
  const { pathname } = useLocation();
  const navegar = useNavigate();
  // Lo que se hace si la persona elige salir; `null` mientras no se está preguntando.
  const [salida, setSalida] = useState<(() => void) | null>(null);

  const conPreguntaPropia = propia !== undefined;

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
    const preguntar = (salir: () => void) => setSalida(() => salir);
    const olvidar = anotarCambios(preguntar);
    const alPedirCierre = antesDeCerrar
      ? (cerrar: () => void) => antesDeCerrar(cerrar, preguntar)
      : conPreguntaPropia
        ? preguntar
        : undefined;
    const olvidarCierre = alPedirCierre && anotarPreguntaAlCerrar(alPedirCierre);
    document.addEventListener("click", alTocar, true);
    window.addEventListener("beforeunload", alCerrar);
    return () => {
      olvidar();
      olvidarCierre?.();
      document.removeEventListener("click", alTocar, true);
      window.removeEventListener("beforeunload", alCerrar);
    };
  }, [hayCambios, conPreguntaPropia, antesDeCerrar, pathname, navegar]);

  if (salida === null) return null;
  return (
    <HojaDePregunta
      {...(propia && { titulo: propia.titulo, confirmar: propia.confirmar, volver: propia.volver })}
      seguir={() => setSalida(null)}
      salir={() => {
        setSalida(null);
        propia?.alSalir();
        salida();
      }}
    />
  );
}

interface PreguntaPropia {
  titulo: string;
  confirmar: string;
  volver: string;
  /** Se eligió salir: lo escrito se descarta. */
  alSalir: () => void;
}

interface Pregunta {
  titulo?: string;
  /** El botón que hace lo que se pregunta. */
  confirmar?: string;
  /** El que no hace nada: también Escape y tocar el velo. */
  volver?: string;
  /** Mientras se espera al servidor no responde ni se cierra. */
  ocupado?: boolean;
  /** Sin esto no hay nada que volver atrás: queda un solo botón, que Escape también toca. */
  seguir?: (() => void) | undefined;
  salir: () => void;
  /** La acción no es la que conviene: "Volver" va arriba y resaltado, y la de confirmar debajo. */
  prudente?: boolean;
  /** Lo que se explica debajo de la pregunta. */
  children?: ReactNode;
}

/**
 * Una pregunta de dos respuestas sobre lo que se está haciendo. Sin más datos es la de los cambios sin guardar:
 * "Seguir editando" primero y "Salir igual". Con `confirmar` y `volver` pregunta por otra acción, con la de confirmar
 * arriba y el foco en la de volver. Sin `seguir` es un aviso con un solo botón.
 */
export function HojaDePregunta({
  titulo = "Tenés cambios sin guardar.",
  confirmar,
  volver,
  ocupado = false,
  seguir,
  salir,
  prudente = false,
  children,
}: Pregunta) {
  const id = useId();
  const idTexto = useId();
  const caja = useRef<HTMLDivElement>(null);
  const encabezado = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(encabezado);
  const botonVolver = useRef<HTMLButtonElement>(null);
  const botonSalir = useRef<HTMLButtonElement>(null);
  const esAccion = confirmar !== undefined;

  // El foco entra al abrir y vuelve a donde estaba al cerrar, salvo que quien la abrió ya lo haya llevado a otro lado.
  // Si aquello ya no está, queda en la hoja de abajo o en lo que la pantalla marca como respaldo, nunca en la página.
  useEffect(() => {
    const anterior = document.activeElement as HTMLElement | null;
    const propia = caja.current;
    (botonVolver.current ?? botonSalir.current)?.focus();
    return () => {
      const actual = document.activeElement;
      // La hoja de abajo toma el foco apenas se queda sin él: si tiene a quien abrió la pregunta, no es un destino elegido.
      const laTomoLaHoja = actual?.matches(".ui-hoja") === true && actual.contains(anterior);
      if (actual !== document.body && !propia?.contains(actual) && !laTomoLaHoja) return;
      if (anterior?.isConnected) anterior.focus();
      if (document.activeElement !== document.body) return;
      const hoja = [...document.querySelectorAll<HTMLElement>(".ui-hoja")].at(-1);
      (hoja ?? document.querySelector<HTMLElement>("[data-foco-de-respaldo]") ?? document.querySelector("main"))?.focus();
    };
  }, []);

  // Sin botones que tomar, el foco queda en la pregunta y no en la página.
  useEffect(() => {
    if (ocupado) caja.current?.focus();
    else if (document.activeElement === caja.current) (botonVolver.current ?? botonSalir.current)?.focus();
  }, [ocupado]);

  function alPulsar(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      // Que no lo atienda además la hoja que haya debajo.
      e.stopPropagation();
      if (!ocupado) (seguir ?? salir)();
    } else if (e.key === "Tab") {
      // Hay dos botones: el foco va de uno al otro y no sale de la hoja.
      e.preventDefault();
      const otro = document.activeElement === botonVolver.current ? botonSalir : botonVolver;
      if (!ocupado) (otro.current ?? botonSalir.current)?.focus();
    }
  }

  const volverPrimero = !esAccion || (prudente && seguir !== undefined);
  const primarioAlConfirmar = seguir === undefined || !volverPrimero;
  const deVolver = seguir && (
    <button ref={botonVolver} type="button" className={`ui-boton ui-boton-${volverPrimero ? "primario" : "secundario"}`} disabled={ocupado} onClick={seguir}>
      {volver ?? "Seguir editando"}
    </button>
  );
  const deSalir = (
    <button ref={botonSalir} type="button" className={`ui-boton ui-boton-${primarioAlConfirmar ? "primario" : "secundario"}`} disabled={ocupado} onClick={salir}>
      {confirmar ?? "Salir igual"}
    </button>
  );

  return createPortal(
    <div className="aviso-cambios" onKeyDown={alPulsar}>
      <div className="aviso-cambios-velo" aria-hidden="true" onClick={ocupado ? undefined : seguir} />
      <div
        ref={caja}
        tabIndex={-1}
        className="aviso-cambios-hoja"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={id}
        aria-describedby={children ? idTexto : undefined}
      >
        <h2 ref={encabezado} id={id}>
          {titulo}
        </h2>
        {children && (
          <div id={idTexto} className="aviso-cambios-texto">
            {children}
          </div>
        )}
        {volverPrimero ? deVolver : deSalir}
        {volverPrimero ? deSalir : deVolver}
      </div>
    </div>,
    document.body,
  );
}
