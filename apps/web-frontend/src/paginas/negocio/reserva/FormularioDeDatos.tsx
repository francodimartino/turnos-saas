import { useEffect, useRef, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { CampoDelFormulario, DatosDelFormulario, ErroresDelFormulario } from "./datos";

interface Props {
  datos: DatosDelFormulario;
  onDatos: (datos: DatosDelFormulario) => void;
  errores: ErroresDelFormulario;
  /** Pide también el email (sin sesión: es adonde se manda el código). */
  conEmail: boolean;
  /** Mensaje general del último intento (error del servidor o aviso), anunciado a los lectores de pantalla. */
  mensaje: string | null;
  enviando: boolean;
  textoBoton: string;
  textoEnviando: string;
  /** Deshabilita el envío por algo ajeno al formulario (la verificación anti-bots todavía no terminó). */
  bloqueado?: boolean;
  /** Pieza extra entre la aceptación y el botón (el widget anti-bots). */
  extra?: ReactNode;
  /** Pide llevar el foco a un campo; un objeto nuevo en cada pedido, aunque el campo sea el mismo. */
  enfocar: { campo: CampoDelFormulario } | null;
  onEnviar: () => void;
}

const ID_DE: Record<CampoDelFormulario, string> = {
  nombre: "reserva-nombre",
  telefono: "reserva-telefono",
  email: "reserva-email",
  aceptaPolitica: "reserva-politica",
};

/** Nombre, teléfono, email (si hace falta) y aceptación de la política. No guarda nada: los valores son del padre. */
export function FormularioDeDatos({ datos, onDatos, errores, conEmail, mensaje, enviando, textoBoton, textoEnviando, bloqueado = false, extra, enfocar, onEnviar }: Props) {
  const formulario = useRef<HTMLFormElement>(null);

  const alEnviar = (e: FormEvent) => {
    e.preventDefault();
    if (enviando) return;
    onEnviar();
  };

  // El padre valida; cada vez que pide enfocar (aunque sea el mismo campo) el foco va a ese campo.
  useEffect(() => {
    if (enfocar !== null) formulario.current?.querySelector<HTMLElement>(`#${ID_DE[enfocar.campo]}`)?.focus();
  }, [enfocar]);

  const idError = (c: CampoDelFormulario) => `reserva-error-${c}`;
  const comunes = (c: CampoDelFormulario) => ({
    "aria-invalid": errores[c] !== undefined ? true : undefined,
    "aria-describedby": errores[c] !== undefined ? idError(c) : undefined,
  });

  return (
    <form ref={formulario} onSubmit={alEnviar} noValidate className="formulario-reserva">
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <div className="campo">
        <label htmlFor="reserva-nombre">Nombre y apellido</label>
        <input
          id="reserva-nombre"
          type="text"
          autoComplete="name"
          maxLength={100}
          value={datos.nombre}
          onChange={(e) => onDatos({ ...datos, nombre: e.target.value })}
          {...comunes("nombre")}
        />
        {errores.nombre !== undefined && (
          <p id={idError("nombre")} className="campo-error">
            {errores.nombre}
          </p>
        )}
      </div>
      <div className="campo">
        <label htmlFor="reserva-telefono">Teléfono (con código de área)</label>
        <input
          id="reserva-telefono"
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          maxLength={30}
          value={datos.telefono}
          onChange={(e) => onDatos({ ...datos, telefono: e.target.value })}
          {...comunes("telefono")}
        />
        {errores.telefono !== undefined && (
          <p id={idError("telefono")} className="campo-error">
            {errores.telefono}
          </p>
        )}
      </div>
      {conEmail && (
        <div className="campo">
          <label htmlFor="reserva-email">Email</label>
          <input
            id="reserva-email"
            type="email"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={254}
            value={datos.email}
            onChange={(e) => onDatos({ ...datos, email: e.target.value })}
            {...comunes("email")}
          />
          <p className="campo-ayuda">Te mandamos ahí un código para confirmar que sos vos.</p>
          {errores.email !== undefined && (
            <p id={idError("email")} className="campo-error">
              {errores.email}
            </p>
          )}
        </div>
      )}
      <div className="campo campo-casilla">
        <label className="casilla" htmlFor="reserva-politica">
          <input
            id="reserva-politica"
            type="checkbox"
            checked={datos.aceptaPolitica}
            onChange={(e) => onDatos({ ...datos, aceptaPolitica: e.target.checked })}
            {...comunes("aceptaPolitica")}
          />
          <span>
            Leí y acepto la{" "}
            <Link to="/privacidad" target="_blank" rel="noopener noreferrer">
              política de privacidad
            </Link>
          </span>
        </label>
        {errores.aceptaPolitica !== undefined && (
          <p id={idError("aceptaPolitica")} className="campo-error">
            {errores.aceptaPolitica}
          </p>
        )}
      </div>
      {extra}
      <button type="submit" className="boton" disabled={enviando || bloqueado}>
        {enviando ? textoEnviando : textoBoton}
      </button>
    </form>
  );
}
