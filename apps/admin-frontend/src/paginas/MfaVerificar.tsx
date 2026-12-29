import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { verificarMfa } from "../api/auth";
import { useSesion } from "../auth/SesionContext";
import { mensajeDeError } from "../compartido/mensajesDeError";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import "./acceso.css";

/** Segundo paso del login de un usuario que ya tiene un factor TOTP verificado. */
export function MfaVerificar() {
  const { pasoMfa, definirPasoMfa, recargar } = useSesion();
  const navegar = useNavigate();
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [terminado, setTerminado] = useState(false);

  if (terminado) return null;
  if (pasoMfa?.paso !== "verificar") return <Navigate to="/login" replace />;
  const { factorId } = pasoMfa;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setEnviando(true);
    try {
      await verificarMfa(factorId, codigo);
      // La navegación de React Router es una transición (se aplica después): mientras tanto esta pantalla no
      // tiene que mandar a login por haber limpiado el paso de MFA.
      setTerminado(true);
      await recargar();
      definirPasoMfa(null);
      navegar("/", { replace: true });
    } catch (err) {
      setTerminado(false);
      setError(mensajeDeError(err, "No se pudo verificar el código"));
      setEnviando(false);
    }
  }

  return (
    <main className="ui-tarjeta acceso">
      <h1>Verificación en dos pasos</h1>
      <p>Escribí el código de 6 dígitos de tu app autenticadora.</p>
      <form onSubmit={(e) => void enviar(e)}>
        <Campo
          etiqueta="Código de 6 dígitos"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="\d{6}"
          maxLength={6}
          required
          value={codigo}
          onChange={(e) => setCodigo(e.target.value.trim())}
        />
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando}>
          Verificar
        </Boton>
      </form>
    </main>
  );
}
