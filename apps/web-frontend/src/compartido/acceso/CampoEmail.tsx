import "./formularios.css";

/** Id del campo, para que quien lo usa pueda llevarle el foco. */
export const ID_CAMPO_EMAIL = "acceso-email";
const ID_ERROR = "acceso-error-email";

interface Props {
  valor: string;
  onCambio: (valor: string) => void;
  error?: string;
  /** La línea de ayuda debajo del campo. */
  ayuda?: string;
}

/** El email al que se manda el código: teclado de email, autocompletado y el error asociado al campo. */
export function CampoEmail({ valor, onCambio, error, ayuda = "Te mandamos ahí un código para confirmar que sos vos." }: Props) {
  return (
    <div className="campo">
      <label htmlFor={ID_CAMPO_EMAIL}>Email</label>
      <input
        id={ID_CAMPO_EMAIL}
        type="email"
        inputMode="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={254}
        value={valor}
        onChange={(e) => onCambio(e.target.value)}
        aria-invalid={error !== undefined ? true : undefined}
        aria-describedby={error !== undefined ? ID_ERROR : undefined}
      />
      {ayuda !== "" && <p className="campo-ayuda">{ayuda}</p>}
      {error !== undefined && (
        <p id={ID_ERROR} className="campo-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
