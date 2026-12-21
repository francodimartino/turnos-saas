import { useEffect, useRef } from "react";

interface Props {
  borrando: boolean;
  /** Por qué no se pudo borrar, si falló. */
  error: string | null;
  /** El borrado pudo haberse hecho sin que lo supiéramos: se ofrece verificar antes de insistir. */
  incierto: boolean;
  onVerificar: () => void;
  onConfirmar: () => void;
  onVolver: () => void;
}

/** La confirmación del borrado: dice qué se borra y qué no, y no hace nada hasta que se la confirma. */
export function BorrarDatos({ borrando, error, incierto, onVerificar, onConfirmar, onVolver }: Props) {
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    titulo.current?.focus();
  }, []);

  return (
    <div role="group" aria-labelledby="borrar-datos-titulo" className="borrar-datos">
      <h3 id="borrar-datos-titulo" ref={titulo} tabIndex={-1}>
        ¿Borrar tus datos?
      </h3>
      <ul>
        <li>Se borran tu nombre, tu teléfono, tu email y la política de privacidad que aceptaste.</li>
        <li>Se borran tus canales de contacto.</li>
        <li>Se cierran todas tus sesiones, en este y en otros dispositivos.</li>
        <li>Se cancelan tus turnos pendientes de aprobación que todavía no empezaron.</li>
        <li>Tus turnos confirmados quedan en la agenda del negocio, sin tus datos.</li>
      </ul>
      <p>
        <strong>No se puede deshacer.</strong>
      </p>
      {error !== null && (
        <p role="alert" className="mensaje-error">
          {error}
        </p>
      )}
      <p className="acciones">
        <button type="button" className="boton boton-peligro" disabled={borrando} onClick={onConfirmar}>
          {borrando ? "Borrando…" : "Sí, borrar mis datos"}
        </button>
        {incierto && (
          <button type="button" className="boton" disabled={borrando} onClick={onVerificar}>
            Verificar mis datos
          </button>
        )}
        <button type="button" className="boton boton-secundario" disabled={borrando} onClick={onVolver}>
          No, volver
        </button>
      </p>
    </div>
  );
}
