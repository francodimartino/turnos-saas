import { useEffect, useRef, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { CampoEmail, ID_CAMPO_EMAIL } from "../../../compartido/acceso/CampoEmail";
import "../../../compartido/acceso/formularios.css";
import type { CampoDelFormulario, DatosDelFormulario, ErroresDelFormulario } from "./datos";

interface Props {
  datos: DatosDelFormulario;
  onDatos: (datos: DatosDelFormulario) => void;
  errores: ErroresDelFormulario;
  /** Pide nombre y WhatsApp (con sesión, a veces solo falta la aceptación). */
  conDatos?: boolean;
  /** Pide la aceptación de la política. */
  conPolitica?: boolean;
  /** Pide también el email (sin sesión: es adonde se manda el código). */
  conEmail: boolean;
  /** Mensaje general del último intento (error del servidor o aviso), anunciado a los lectores de pantalla. */
  mensaje: string | null;
  enviando: boolean;
  textoBoton: string;
  textoEnviando: string;
  /** Pieza extra entre la aceptación y el botón (la verificación anti-robots). */
  extra?: ReactNode;
  /** Pide llevar el foco a un campo; un objeto nuevo en cada pedido, aunque el campo sea el mismo. */
  enfocar: { campo: CampoDelFormulario } | null;
  onEnviar: () => void;
}

const ID_DE: Record<CampoDelFormulario, string> = {
  nombre: "reserva-nombre",
  telefono: "reserva-telefono",
  email: ID_CAMPO_EMAIL,
  aceptaPolitica: "reserva-politica",
};

/** Nombre, WhatsApp, email y aceptación de la política. No guarda nada: los valores son del padre. */
export function FormularioDeDatos({ datos, onDatos, errores, conDatos = true, conPolitica = true, conEmail, mensaje, enviando, textoBoton, textoEnviando, extra, enfocar, onEnviar }: Props) {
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
  const error = (c: CampoDelFormulario) =>
    errores[c] !== undefined && (
      <p id={idError(c)} className="campo-error" role="alert">
        {errores[c]}
      </p>
    );

  return (
    <form ref={formulario} onSubmit={alEnviar} noValidate className="formulario">
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      {conDatos && (
        <>
          <div className="campo">
            <label htmlFor="reserva-nombre">Nombre</label>
            <input
              id="reserva-nombre"
              type="text"
              autoComplete="name"
              maxLength={100}
              value={datos.nombre}
              onChange={(e) => onDatos({ ...datos, nombre: e.target.value })}
              {...comunes("nombre")}
            />
            {error("nombre")}
          </div>
          <div className="campo">
            <label htmlFor="reserva-telefono">WhatsApp</label>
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
            {error("telefono")}
          </div>
        </>
      )}
      {conEmail && (
        <CampoEmail valor={datos.email} onCambio={(email) => onDatos({ ...datos, email })} error={errores.email} ayuda="Ahí te llega el código para confirmar." />
      )}
      {conPolitica && <div className="campo campo-casilla">
        <label className="casilla" htmlFor="reserva-politica">
          <input
            id="reserva-politica"
            type="checkbox"
            checked={datos.aceptaPolitica}
            onChange={(e) => onDatos({ ...datos, aceptaPolitica: e.target.checked })}
            {...comunes("aceptaPolitica")}
          />
          <span>
            Acepto la{" "}
            <Link to="/privacidad" target="_blank" rel="noopener noreferrer">
              política de privacidad
            </Link>
            .
          </span>
        </label>
        {error("aceptaPolitica")}
      </div>}
      {extra}
      <button type="submit" className="reserva-principal" disabled={enviando}>
        {enviando ? textoEnviando : textoBoton}
      </button>
    </form>
  );
}
