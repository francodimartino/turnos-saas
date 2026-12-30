import { useId, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import type { Negocio } from "../api/auth";
import { useSesion } from "../auth/SesionContext";
import { mensajeDeError } from "../compartido/errores";
import { hayCambiosSinGuardar, pedirSalida } from "../compartido/salidas";
import "./selectorNegocio.css";

/**
 * Selector del encabezado para pasar a otro negocio sin cerrar sesión. Es una lista que se despliega y no un
 * `<select>`: con teclado, recorrer las opciones no tiene que cambiar de negocio.
 */
export function SelectorNegocio({ negocios, actual }: { negocios: readonly Negocio[]; actual: string }) {
  const { entrar } = useSesion();
  const navegar = useNavigate();
  const [abierto, setAbierto] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [entrando, setEntrando] = useState(false);
  const boton = useRef<HTMLButtonElement>(null);
  const id = useId();
  const nombre = negocios.find((n) => n.id === actual)?.nombre ?? "Elegí un negocio";

  function cerrar() {
    setAbierto(false);
    boton.current?.focus();
  }

  function alPulsar(e: KeyboardEvent) {
    if (e.key !== "Escape" || !abierto) return;
    e.stopPropagation();
    cerrar();
  }

  function elegir(negocio: Negocio) {
    if (negocio.id === actual) {
      cerrar();
      return;
    }
    // Con cambios sin guardar se pregunta antes de entrar al otro negocio, y la lista no queda abierta detrás.
    if (hayCambiosSinGuardar()) cerrar();
    pedirSalida(() => void cambiar(negocio));
  }

  async function cambiar(negocio: Negocio) {
    setError(null);
    setEntrando(true);
    try {
      const resultado = await entrar(negocio.id, () => navegar("/", { replace: true }));
      if (resultado !== "ok") navegar(resultado);
    } catch (e) {
      setError(mensajeDeError(e));
      setEntrando(false);
    }
  }

  return (
    <div
      className="selector-negocio"
      onKeyDown={alPulsar}
      onBlur={(e) => e.relatedTarget && !e.currentTarget.contains(e.relatedTarget) && setAbierto(false)}
    >
      <button
        ref={boton}
        type="button"
        className="selector-negocio-boton"
        aria-label={`Cambiar de negocio. Ahora: ${nombre}`}
        aria-expanded={abierto}
        aria-controls={id}
        onClick={() => setAbierto((v) => !v)}
      >
        <span className="selector-negocio-nombre">{nombre}</span>
        <span aria-hidden="true">▾</span>
      </button>
      <ul id={id} className="selector-negocio-lista" aria-label="Tus negocios" hidden={!abierto}>
        {negocios.map((n) => (
          <li key={n.id}>
            <button type="button" aria-current={n.id === actual} disabled={entrando} onClick={() => elegir(n)}>
              {n.nombre}
            </button>
          </li>
        ))}
      </ul>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
