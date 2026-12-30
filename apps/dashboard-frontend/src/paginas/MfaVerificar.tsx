import { useRef, useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { verificarMfa } from "../api/auth";
import { ErrorApi } from "../api/cliente";
import { SalidaDeMfa } from "../auth/SalidaDeMfa";
import { useSesion } from "../auth/SesionContext";
import { useTerminarMfa } from "../auth/useTerminarMfa";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";

/** Segundo paso del login de un usuario que ya tiene un factor TOTP verificado. */
export function MfaVerificar() {
  const { pasoMfa } = useSesion();
  const terminar = useTerminarMfa();
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [codigoMal, setCodigoMal] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const campoCodigo = useRef<HTMLInputElement>(null);
  const [terminado, setTerminado] = useState(false);

  if (terminado) return null;
  if (pasoMfa?.paso !== "verificar") return <Navigate to="/login" replace />;
  const { factorId } = pasoMfa;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setCodigoMal(false);
    setEnviando(true);
    try {
      await verificarMfa(factorId, codigo);
      // La navegación de React Router es una transición (se aplica después): mientras tanto esta pantalla no
      // tiene que mandar a login por haber limpiado el paso de MFA.
      setTerminado(true);
      await terminar();
    } catch (err) {
      setTerminado(false);
      if (err instanceof ErrorApi && err.codigo === "codigo_mfa_invalido") {
        setCodigoMal(true);
        campoCodigo.current?.focus();
        campoCodigo.current?.select();
      } else setError(err instanceof ErrorApi ? err.message : "No se pudo verificar el código");
      setEnviando(false);
    }
  }

  return (
    <Entrada titulo="Un paso más." proposito="Verificación en dos pasos">
      <p>Escribí el código de 6 dígitos de tu app autenticadora.</p>
      <form onSubmit={(e) => void enviar(e)}>
        <Campo
          ref={campoCodigo}
          etiqueta="Código de 6 dígitos"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="\d{6}"
          maxLength={6}
          required
          value={codigo}
          onChange={(e) => setCodigo(e.target.value.trim())}
          error={codigoMal ? "Ese código no es. Probá con el nuevo." : undefined}
        />
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando}>
          {enviando ? "Confirmando…" : "Verificar"}
        </Boton>
      </form>
      <SalidaDeMfa />
    </Entrada>
  );
}
