import { Link } from "react-router-dom";
import { Boton } from "../../compartido/ui/Boton";
import { Hoja } from "../../compartido/ui/Hoja";

interface Props {
  slug: string;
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
export function BorrarDatos({ slug, borrando, error, incierto, onVerificar, onConfirmar, onVolver }: Props) {
  return (
    <Hoja titulo="¿Borrar tus datos?" textoCerrar="Volver" bloqueada={borrando} alCerrar={onVolver}>
      <ul className="borrar-datos">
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
      <Boton variante="peligro" disabled={borrando} onClick={onConfirmar}>
        {borrando ? "Borrando…" : "Sí, borrar mis datos"}
      </Boton>
      {incierto && (
        <Boton disabled={borrando} onClick={onVerificar}>
          Verificar mis datos
        </Boton>
      )}
      {incierto && (
        <Link to={`/${slug}/mis-turnos`} className="ui-enlace-suelto">
          Ver mis turnos
        </Link>
      )}
    </Hoja>
  );
}
