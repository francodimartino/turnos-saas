import { useCallback, useEffect, useId, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { Pestana } from "../compartido/ui/Pestana";
import type { Seccion } from "./permisos";

const ENFOCABLES = "a[href], button:not(:disabled)";

interface Props {
  /** Ya filtradas por permisos. */
  secciones: readonly Seccion[];
  alSalir: () => void;
}

/** Pestañas del panel y "Más" con el resto de las secciones y el cierre de sesión. */
export function Navegacion({ secciones, alSalir }: Props) {
  const { pathname } = useLocation();
  const enBarra = secciones.filter((s) => s.enBarra);
  const resto = secciones.filter((s) => !s.enBarra);

  return (
    <nav className="marco-nav" aria-label="Secciones">
      <ul className="marco-pestanas">
        {enBarra.map((s) => (
          <li key={s.ruta}>
            <Pestana s={s} />
          </li>
        ))}
      </ul>
      {/* La `key` cierra "Más" al cambiar de pantalla. */}
      <Mas key={pathname} secciones={resto} actual={resto.some((s) => pathname.startsWith(s.ruta))} alSalir={alSalir} />
    </nav>
  );
}

/** Menú desplegable en la computadora y hoja inferior en el celular: atrapa el foco y se cierra con Escape. */
function Mas({ secciones, actual, alSalir }: Props & { actual: boolean }) {
  const [abierto, setAbierto] = useState(false);
  const id = useId();
  const tituloId = useId();
  const boton = useRef<HTMLButtonElement>(null);
  const hoja = useRef<HTMLDivElement>(null);

  const cerrar = useCallback(() => {
    setAbierto(false);
    boton.current?.focus();
  }, []);

  useEffect(() => {
    if (!abierto) return;
    const enfocables = () => [...(hoja.current?.querySelectorAll<HTMLElement>(ENFOCABLES) ?? [])];
    enfocables()[0]?.focus();
    function alPulsar(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        cerrar();
        return;
      }
      if (e.key !== "Tab") return;
      const items = enfocables();
      const i = items.indexOf(document.activeElement as HTMLElement);
      const salePorArriba = e.shiftKey && i <= 0;
      const salePorAbajo = !e.shiftKey && (i === -1 || i === items.length - 1);
      if (!salePorArriba && !salePorAbajo) return;
      e.preventDefault();
      items[salePorArriba ? items.length - 1 : 0]?.focus();
    }
    document.addEventListener("keydown", alPulsar);
    return () => document.removeEventListener("keydown", alPulsar);
  }, [abierto, cerrar]);

  return (
    <div className="marco-mas">
      <button
        ref={boton}
        type="button"
        className="ui-pestana"
        aria-haspopup="dialog"
        aria-expanded={abierto}
        aria-controls={abierto ? id : undefined}
        data-activa={actual}
        onClick={() => setAbierto((v) => !v)}
      >
        Más
      </button>
      {abierto && (
        <>
          <div className="marco-velo" aria-hidden="true" onClick={cerrar} />
          <div ref={hoja} id={id} className="marco-hoja" role="dialog" aria-modal="true" aria-labelledby={tituloId} tabIndex={-1}>
            <h2 id={tituloId} className="ui-solo-lectores">
              Más
            </h2>
            <ul className="marco-lista">
              {secciones.map((s) => (
                <li key={s.ruta}>
                  <NavLink className="marco-enlace" to={s.ruta} onClick={cerrar}>
                    {s.etiqueta}
                  </NavLink>
                </li>
              ))}
            </ul>
            <button
              type="button"
              className="marco-salir"
              onClick={() => {
                // La hoja se cierra primero: si hay que preguntar por cambios sin guardar, no queda debajo.
                cerrar();
                alSalir();
              }}
            >
              Cerrar sesión
            </button>
            <button type="button" className="marco-cerrar" onClick={cerrar}>
              Cerrar
            </button>
          </div>
        </>
      )}
    </div>
  );
}
