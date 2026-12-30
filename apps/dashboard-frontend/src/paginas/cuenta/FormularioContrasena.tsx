import { useRef, useState, type FormEvent } from "react";
import { cambiarContrasena } from "../../api/cuenta";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { mensajeDeCuenta } from "../../compartido/mensajesCuenta";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { incumplimientoDePolitica, TEXTO_POLITICA } from "../../compartido/politicaContrasena";

type Resultado =
  | { tipo: "exito"; otrasSesionesCerradas: boolean }
  | { tipo: "cancelado" }
  | { tipo: "error"; mensaje: string };

/** Cambio de la propia contraseña: valida la política en el cliente (el servidor la vuelve a validar). */
export function FormularioContrasena() {
  const reautenticar = useReautenticar();
  const [actual, setActual] = useState("");
  const [nueva, setNueva] = useState("");
  const [repetida, setRepetida] = useState("");
  const [campos, setCampos] = useState<Record<string, string>>({});
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const [formulario, enfocarError] = useFocoEnError<HTMLFormElement>();

  function validar(): Record<string, string> {
    const errores: Record<string, string> = {};
    if (actual === "") errores["actual"] = "Escribí tu contraseña actual.";
    const politica = incumplimientoDePolitica(nueva);
    if (nueva === "") errores["nueva"] = "Escribí la contraseña nueva.";
    else if (politica !== null) errores["nueva"] = politica;
    else if (nueva === actual) errores["nueva"] = "La contraseña nueva tiene que ser distinta de la actual.";
    if (repetida !== nueva) errores["repetida"] = "Las contraseñas nuevas no coinciden.";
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
    enCurso.current = true;
    setEnviando(true);
    try {
      const r = await reautenticar(() => cambiarContrasena(actual, nueva));
      setActual("");
      setNueva("");
      setRepetida("");
      setResultado({ tipo: "exito", otrasSesionesCerradas: r.otras_sesiones_cerradas });
    } catch (err) {
      if (esAccionCancelada(err)) {
        setResultado({ tipo: "cancelado" });
      } else {
        setResultado({ tipo: "error", mensaje: mensajeDeCuenta(err, "No pudimos cambiar la contraseña. Probá de nuevo.") });
        // Una contraseña actual incorrecta se corrige en su campo; la nueva y la repetida se conservan.
        setActual("");
      }
    } finally {
      enCurso.current = false;
      setEnviando(false);
      enfocarError();
    }
  }

  return (
    <form ref={formulario} className="ajustes-tarjeta" aria-label="Cambiar contraseña" onSubmit={(e) => void enviar(e)} noValidate>
      <AvisoDeCambios hayCambios={actual !== "" || nueva !== "" || repetida !== ""} />
      <Campo etiqueta="Contraseña actual" error={campos["actual"]}>
        {(a) => (
          <input
            {...a}
            type="password"
            autoComplete="current-password"
            maxLength={1024}
            value={actual}
            disabled={enviando}
            onChange={(e) => setActual(e.target.value)}
          />
        )}
      </Campo>
      <Campo etiqueta="Contraseña nueva" ayuda={TEXTO_POLITICA} error={campos["nueva"]}>
        {(a) => (
          <input
            {...a}
            type="password"
            autoComplete="new-password"
            maxLength={1024}
            value={nueva}
            disabled={enviando}
            onChange={(e) => setNueva(e.target.value)}
          />
        )}
      </Campo>
      <Campo etiqueta="Repetí la contraseña nueva" error={campos["repetida"]}>
        {(a) => (
          <input
            {...a}
            type="password"
            autoComplete="new-password"
            maxLength={1024}
            value={repetida}
            disabled={enviando}
            onChange={(e) => setRepetida(e.target.value)}
          />
        )}
      </Campo>
      {resultado?.tipo === "error" && <p data-resultado tabIndex={-1} role="alert">{resultado.mensaje}</p>}
      {resultado?.tipo === "cancelado" && (
        <p data-resultado tabIndex={-1} role="status">No se cambió la contraseña: cancelaste la confirmación de identidad.</p>
      )}
      {resultado?.tipo === "exito" && (
        <p data-resultado tabIndex={-1} role="status">
          {resultado.otrasSesionesCerradas
            ? "Listo, cambiaste tu contraseña. Cerramos tus otras sesiones: en tus otros dispositivos vas a tener que ingresar de nuevo. Esta sesión sigue abierta."
            : "Listo, cambiaste tu contraseña."}
        </p>
      )}
      <div>
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? "Cambiando…" : "Cambiar contraseña"}
        </button>
      </div>
    </form>
  );
}
