import { useRef, useState, type FormEvent } from "react";
import { obtenerSesion } from "../../api/auth";
import { solicitarCambioEmail } from "../../api/cuenta";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { mensajeDeCuenta } from "../../compartido/mensajesCuenta";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useSinSaber } from "../../compartido/useSinSaber";
import { incumplimientoDeEmail, LARGO_MAXIMO_EMAIL } from "./validacionEmail";

type Resultado =
  | { tipo: "exito"; email: string; vigenciaHoras: number }
  | { tipo: "cancelado" }
  | { tipo: "error"; mensaje: string };

function textoVigencia(horas: number): string {
  return horas === 1 ? "1 hora" : `${horas} horas`;
}

/** Pedido de cambio del propio email: el enlace de confirmación va al email nuevo y el actual no cambia hasta usarlo. */
export function FormularioEmail({ alCerrar }: { alCerrar: () => void }) {
  const reautenticar = useReautenticar();
  const duda = useSinSaber();
  const [email, setEmail] = useState("");
  const [contrasena, setContrasena] = useState("");
  const [campos, setCampos] = useState<Record<string, string>>({});
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const [formulario, enfocarError] = useFocoEnError<HTMLFormElement>();

  function validar(): Record<string, string> {
    const errores: Record<string, string> = {};
    const problema = incumplimientoDeEmail(email);
    if (problema !== null) errores["email"] = problema;
    if (contrasena === "") errores["contrasena"] = "Escribí tu contraseña actual.";
    return errores;
  }

  async function enviar(e: FormEvent) {
    e.preventDefault();
    // Un segundo envío mientras el primero sigue en curso no sale (el estado tarda un render en reflejarse).
    if (enCurso.current) return;
    const errores = validar();
    setCampos(errores);
    setResultado(null);
    if (Object.keys(errores).length > 0) {
      enfocarError();
      return;
    }
    const destino = email.trim();
    enCurso.current = true;
    setEnviando(true);
    try {
      const r = await reautenticar(() => solicitarCambioEmail(destino, contrasena));
      setEmail("");
      setContrasena("");
      setResultado({ tipo: "exito", email: destino, vigenciaHoras: r.vigencia_horas });
    } catch (err) {
      if (esAccionCancelada(err)) {
        setResultado({ tipo: "cancelado" });
      } else if (!duda.preguntar(err, obtenerSesion, alCerrar)) {
        setResultado({ tipo: "error", mensaje: mensajeDeCuenta(err, "No pudimos pedir el cambio de email. Probá de nuevo.") });
        // La contraseña no se conserva tras un rechazo; el email escrito sí, para corregir solo lo que falló.
        setContrasena("");
      }
    } finally {
      enCurso.current = false;
      setEnviando(false);
      enfocarError();
    }
  }

  return (
    <form ref={formulario} className="ajustes-tarjeta" aria-label="Cambiar email" onSubmit={(e) => void enviar(e)} noValidate>
      <AvisoDeCambios hayCambios={email !== "" || contrasena !== ""} />
      {duda.hoja}
      <Campo etiqueta="Email nuevo" error={campos["email"]}>
        {(a) => (
          <input
            {...a}
            type="email"
            autoComplete="email"
            maxLength={LARGO_MAXIMO_EMAIL + 1}
            value={email}
            disabled={enviando}
            onChange={(e) => setEmail(e.target.value)}
          />
        )}
      </Campo>
      <Campo etiqueta="Contraseña actual (para cambiar el email)" error={campos["contrasena"]}>
        {(a) => (
          <input
            {...a}
            type="password"
            autoComplete="current-password"
            maxLength={1024}
            value={contrasena}
            disabled={enviando}
            onChange={(e) => setContrasena(e.target.value)}
          />
        )}
      </Campo>
      {resultado?.tipo === "error" && <p data-resultado tabIndex={-1} role="alert">{resultado.mensaje}</p>}
      {resultado?.tipo === "cancelado" && (
        <p data-resultado tabIndex={-1} role="status">No se pidió el cambio de email: cancelaste la confirmación de identidad.</p>
      )}
      {resultado?.tipo === "exito" && (
        <p data-resultado tabIndex={-1} role="status">
          Te enviamos un enlace de confirmación a {resultado.email}. Tu email no cambia hasta que abras ese enlace y
          confirmes (vale {textoVigencia(resultado.vigenciaHoras)}).
        </p>
      )}
      <div>
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? "Enviando…" : "Cambiar email"}
        </button>
      </div>
    </form>
  );
}
