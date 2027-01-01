import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { Boton } from "./Boton";
import { clases } from "./clases";
import { ContextoPasoDeHoja } from "./pasoDeHoja";
import { useTituloAjustado } from "./useTituloAjustado";

const FOCALIZABLES =
  'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], summary, [tabindex]:not([tabindex="-1"])';

/** Las hojas abiertas, en orden: el teclado lo atiende la de arriba. */
const pila: symbol[] = [];

interface Props {
  /** Título visible; también es el nombre del diálogo. */
  titulo?: string;
  /** Nombre del diálogo cuando no lleva título visible. */
  etiqueta?: string;
  alCerrar: () => void;
  textoCerrar?: string;
  /** Con un pedido en curso no se cierra (ni con el botón, ni con Escape, ni por el velo): la respuesta se ve acá. */
  bloqueada?: boolean;
  /** Entre 768 y 1199 px se muestra como cajón a un costado en lugar de ventana centrada. */
  lateral?: boolean;
  /**
   * Otra vestimenta para la misma hoja: las clases pasan a ser `{piel}-velo`, `{piel}-hoja`, `{piel}-hoja-titulo` y
   * `{piel}-hoja-cerrar`, y se dibuja donde se la usa (hereda los colores de la página) en lugar de al final del documento.
   */
  piel?: string | undefined;
  className?: string | undefined;
  /** Al abrir, el foco va a la opción elegida (si hay una) y no a la hoja. */
  enfocarElegida?: boolean;
  children: ReactNode;
}

/**
 * Hoja: sube desde abajo en el celular y es una ventana de 480 px desde 768. Atrapa el foco, se cierra con Escape, con
 * el botón o tocando el velo, y devuelve el foco a lo que la abrió; si eso ya no está, a `[data-foco-de-respaldo]`. Con
 * una confirmación abierta adentro (`usePasoDeHoja`) no muestra su botón, y Escape y el velo hacen de "Volver".
 */
export function Hoja({ titulo, etiqueta, alCerrar, textoCerrar = "Cerrar", bloqueada = false, lateral = false, piel, className, enfocarElegida = false, children }: Props) {
  const idTitulo = useId();
  const panel = useRef<HTMLDivElement>(null);
  const encabezado = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(encabezado);
  const [origen] = useState(() => document.activeElement);
  const cerrar = useRef(alCerrar);
  // Los pasos abiertos adentro, en orden: Escape y el velo vuelven del último.
  const [pasos, setPasos] = useState<readonly RefObject<() => void>[]>([]);
  const anotarPaso = useCallback((volver: RefObject<() => void>) => {
    setPasos((antes) => [...antes, volver]);
    return () => setPasos((antes) => antes.filter((p) => p !== volver));
  }, []);
  useLayoutEffect(() => {
    const paso = pasos[pasos.length - 1];
    cerrar.current = bloqueada ? () => undefined : paso ? () => paso.current() : alCerrar;
  });

  useEffect(() => {
    const yo = Symbol("hoja");
    pila.push(yo);
    const desplazamiento = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const elegida = enfocarElegida ? panel.current?.querySelector<HTMLElement>('[aria-pressed="true"], input:checked') : null;
    (elegida ?? panel.current)?.focus();

    function alTeclear(e: KeyboardEvent) {
      const caja = panel.current;
      // Una tecla que ya atendió un diálogo de encima (la pregunta por los cambios sin guardar) no vuelve a actuar.
      if (pila[pila.length - 1] !== yo || !caja || e.defaultPrevented) return;
      // Otro diálogo por encima (p. ej. confirmar la identidad) maneja su propio teclado.
      if (document.activeElement !== document.body && !caja.contains(document.activeElement)) return;
      if (document.activeElement === document.body && document.querySelector('[role="dialog"]:not([data-hoja])')) return;
      if (e.key === "Escape") {
        e.preventDefault();
        cerrar.current();
        return;
      }
      if (e.key !== "Tab") return;
      // `:disabled` alcanza también a lo que deshabilita un `fieldset`.
      const items = [...caja.querySelectorAll<HTMLElement>(FOCALIZABLES)].filter((x) => !x.matches(":disabled"));
      const primero = items[0];
      const ultimo = items[items.length - 1];
      if (!primero || !ultimo) {
        // Todo deshabilitado mientras se espera: el foco no se va a lo que está detrás.
        e.preventDefault();
        caja.focus();
        return;
      }
      const actual = document.activeElement;
      if (e.shiftKey && (actual === primero || actual === caja || actual === document.body)) {
        e.preventDefault();
        ultimo.focus();
      } else if (!e.shiftKey && (actual === ultimo || actual === document.body)) {
        e.preventDefault();
        primero.focus();
      }
    }
    document.addEventListener("keydown", alTeclear);
    return () => {
      document.removeEventListener("keydown", alTeclear);
      // Si se va una hoja que tiene otra encima, el foco sigue en la de arriba.
      const tapada = pila[pila.length - 1] !== yo;
      pila.splice(pila.indexOf(yo), 1);
      document.body.style.overflow = desplazamiento;
      if (tapada) return;
      if (origen instanceof HTMLElement && origen.isConnected && origen !== document.body) origen.focus();
      else document.querySelector<HTMLElement>("[data-foco-de-respaldo]")?.focus();
    };
  }, [origen, enfocarElegida]);

  // Si lo que tenía el foco desapareció o quedó deshabilitado, el foco vuelve a la hoja y no a la página.
  useLayoutEffect(() => {
    const caja = panel.current;
    const actual = document.activeElement;
    if (actual === document.body || (actual !== null && caja?.contains(actual) && actual.matches(":disabled"))) {
      caja?.focus();
    }
  });

  const hoja = (
    <div
      className={piel ? `${piel}-velo` : clases("ui-velo", lateral && "ui-velo-lateral")}
      onMouseDown={(e) => {
        if (e.target !== e.currentTarget) return;
        // Sin esto el navegador manda el foco a la página después de devolverlo a lo que abrió la hoja.
        e.preventDefault();
        cerrar.current();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titulo ? idTitulo : undefined}
        aria-label={titulo ? undefined : etiqueta}
        data-hoja=""
        className={clases(piel ? `${piel}-hoja` : "ui-hoja", className)}
        tabIndex={-1}
      >
        {titulo && (
          <h2 ref={encabezado} id={idTitulo} className={piel ? `${piel}-hoja-titulo` : "ui-hoja-titulo"}>
            {titulo}
          </h2>
        )}
        <ContextoPasoDeHoja value={anotarPaso}>{children}</ContextoPasoDeHoja>
        {pasos.length === 0 &&
          (piel ? (
            <button type="button" className={`${piel}-hoja-cerrar`} disabled={bloqueada} onClick={alCerrar}>
              {textoCerrar}
            </button>
          ) : (
            <Boton variante="contorno" className="ui-hoja-cerrar" disabled={bloqueada} onClick={alCerrar}>
              {textoCerrar}
            </Boton>
          ))}
      </div>
    </div>
  );
  return piel ? hoja : createPortal(hoja, document.body);
}
