import { ErrorApi } from "../../api/cliente";
import { cambiarContrasena } from "../../api/cuenta";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { mensajeDeCuenta } from "../../compartido/mensajesCuenta";
import { useSinSaber } from "../../compartido/useSinSaber";
import { TEXTO_POLITICA } from "../../compartido/contrasena/politicaContrasena";
import {
  ETIQUETAS,
  FALLO_AL_CAMBIAR,
  TEXTO_CAMBIANDO,
  TEXTO_CAMBIAR,
  TEXTO_CANCELADO,
  textoDeExito,
  useCambioContrasena,
} from "../../compartido/contrasena/useCambioContrasena";

/** Con las otras sesiones sin cerrar el servidor responde un error, pero el cambio ya se sabe hecho. */
const cambioConocido = (e: unknown) => e instanceof ErrorApi && e.codigo === "sesiones_no_cerradas";

/** Cambio de la propia contraseña. El estado y el envío son los de `useCambioContrasena`. */
export function FormularioContrasena({ alCerrar }: { alCerrar: () => void }) {
  const reautenticar = useReautenticar();
  const duda = useSinSaber();
  const { actual, nueva, repetida, setActual, setNueva, setRepetida, campos, resultado, enviando, hayCambios, formulario, enviar } =
    useCambioContrasena({
      cambiar: cambiarContrasena,
      reautenticar,
      esCancelada: esAccionCancelada,
      mensajeDeError: (e) => mensajeDeCuenta(e, FALLO_AL_CAMBIAR),
      // No hay nada que volver a leer: al verlo, el formulario se cierra con los campos vacíos.
      esIncierto: (e) => !cambioConocido(e) && duda.preguntar(e, () => Promise.resolve(), alCerrar),
    });

  return (
    <form ref={formulario} className="ajustes-tarjeta" aria-label={TEXTO_CAMBIAR} onSubmit={(e) => void enviar(e)} noValidate>
      <AvisoDeCambios hayCambios={hayCambios} />
      {duda.hoja}
      <Campo etiqueta={ETIQUETAS.actual} error={campos["actual"]}>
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
      <Campo etiqueta={ETIQUETAS.nueva} ayuda={TEXTO_POLITICA} error={campos["nueva"]}>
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
      <Campo etiqueta={ETIQUETAS.repetida} error={campos["repetida"]}>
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
          {textoDeExito(resultado.otrasSesionesCerradas)}
        </p>
      )}
      <div>
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? TEXTO_CAMBIANDO : TEXTO_CAMBIAR}
        </button>
      </div>
    </form>
  );
}
