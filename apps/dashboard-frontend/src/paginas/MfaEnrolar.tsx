import { useEffect, useRef, useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { enrolarMfa, obtenerSesion, verificarMfa, type EnrolamientoMfa } from "../api/auth";
import { ErrorApi } from "../api/cliente";
import { SalidaDeMfa } from "../auth/SalidaDeMfa";
import { useSesion } from "../auth/SesionContext";
import { useTerminarMfa } from "../auth/useTerminarMfa";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { useSinSaber } from "../compartido/useSinSaber";

/** Alta del factor TOTP de un owner sin MFA: muestra el QR, pide el primer código y abre la sesión aal2. */
export function MfaEnrolar() {
  const { pasoMfa, recordarFactorMfa, recargar } = useSesion();
  const navegar = useNavigate();
  const duda = useSinSaber();
  const terminar = useTerminarMfa();
  const [factor, setFactor] = useState<EnrolamientoMfa | null>(null);
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [codigoMal, setCodigoMal] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const campoCodigo = useRef<HTMLInputElement>(null);
  const [terminado, setTerminado] = useState(false);
  const pedido = useRef(false);
  const habilitado = pasoMfa?.paso === "enrolar";

  useEffect(() => {
    // Cada enrolamiento crea un factor nuevo en el servidor: se pide una sola vez por visita.
    if (!habilitado || pedido.current) return;
    pedido.current = true;
    enrolarMfa()
      .then(setFactor)
      .catch((err: unknown) =>
        setError(err instanceof ErrorApi ? err.message : "No se pudo iniciar la configuración de MFA"),
      );
  }, [habilitado]);

  if (terminado) return null;
  if (!habilitado) return <Navigate to="/login" replace />;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (!factor || duda.hoja) return;
    setError(null);
    setCodigoMal(false);
    setEnviando(true);
    try {
      await verificarMfa(factor.factor_id, codigo);
      recordarFactorMfa(factor.factor_id);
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
      } else {
        // Pudo haber quedado activada: con sesión se entra; sin ella, al ingresar se ve si pide el código.
        const comprobar = () => void recargar().then((s) => navegar(s ? "/" : "/login", { replace: true }));
        if (!duda.preguntar(err, obtenerSesion, comprobar)) {
          setError(err instanceof ErrorApi ? err.message : "No se pudo verificar el código");
        }
      }
      setEnviando(false);
    }
  }

  return (
    <Entrada titulo="Configurá la verificación en dos pasos">
      <p>Escaneá el código QR con tu app autenticadora y escribí el código de 6 dígitos que muestra.</p>
      {!factor && !error && (
        <>
          <p role="status" className="ui-solo-lectores">
            Cargando…
          </p>
          <div className="entrada-esqueleto entrada-qr" aria-busy="true">
            <span aria-hidden="true" />
          </div>
        </>
      )}
      {factor && (
        <>
          <img src={factor.qr_code} alt="Código QR para la app autenticadora" width={200} height={200} />
          <p>
            ¿No podés escanearlo? Cargá esta clave a mano: <code>{factor.secret}</code>
          </p>
        </>
      )}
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
        {duda.hoja}
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={!factor || enviando || duda.hoja !== null}>
          {enviando ? "Confirmando…" : "Activar"}
        </Boton>
      </form>
      <SalidaDeMfa />
    </Entrada>
  );
}
