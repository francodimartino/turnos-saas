import { cambiarContrasena } from "../../api/cuenta";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { mensajeDeCuenta } from "../../compartido/mensajesCuenta";
import { TEXTO_POLITICA } from "../../compartido/contrasena/politicaContrasena";
import { TEXTO_CANCELADO, useCambioContrasena } from "../../compartido/contrasena/useCambioContrasena";

/** Cambio de la propia contraseña. El estado y el envío son los de `useCambioContrasena`. */
export function FormularioContrasena() {
  const reautenticar = useReautenticar();
  const { actual, nueva, repetida, setActual, setNueva, setRepetida, campos, resultado, enviando, hayCambios, formulario, enviar } =
    useCambioContrasena({
      cambiar: cambiarContrasena,
      reautenticar,
      esCancelada: esAccionCancelada,
      mensajeDeError: (e) => mensajeDeCuenta(e, "No pudimos cambiar la contraseña. Probá de nuevo."),
    });

  return (
    <form ref={formulario} className="ajustes-tarjeta" aria-label="Cambiar contraseña" onSubmit={(e) => void enviar(e)} noValidate>
      <AvisoDeCambios hayCambios={hayCambios} />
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
        <p data-resultado tabIndex={-1} role="status">{TEXTO_CANCELADO}</p>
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
