import { NoSabemos } from "../../compartido/NoSabemos";
import { Boton } from "../../compartido/ui/Boton";
import { Hoja } from "../../compartido/ui/Hoja";

interface Props {
  borrando: boolean;
  /** Por qué no se pudo borrar, si el servidor aseguró que no se hizo. */
  error: string | null;
  /** El borrado pudo haberse hecho sin que lo supiéramos: solo queda ver cómo quedó. */
  incierto: boolean;
  onVerificar: (senal: AbortSignal) => Promise<string | null>;
  onConfirmar: () => void;
  onVolver: () => void;
}

/** La confirmación del borrado: dice qué se borra y qué no, y no hace nada hasta que se la confirma. */
export function BorrarDatos({ borrando, error, incierto, onVerificar, onConfirmar, onVolver }: Props) {
  return (
    <Hoja titulo="¿Borrar tus datos?" textoCerrar="Volver" bloqueada={borrando} alCerrar={onVolver}>
      {incierto ? (
        <NoSabemos que="baja" estilo="panel" onVer={onVerificar} />
      ) : (
        <>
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
        </>
      )}
    </Hoja>
  );
}
