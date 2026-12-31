import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../api/cliente";
import { cambiarContrasena } from "../../api/cuenta";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { TEXTO_POLITICA } from "../../compartido/contrasena/politicaContrasena";
import { TEXTO_CANCELADO, useCambioContrasena } from "../../compartido/contrasena/useCambioContrasena";
import { mensajeDeError } from "../../compartido/mensajesDeError";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";

/** Lo que vuelve a Configuración desde acá: la pantalla deja el foco en la fila que se tocó. */
export const DESDE_CONTRASENA = { desde: "contrasena" } as const;

/** Sin respuesta, o con un fallo del servidor que no dice en qué quedó, no se afirma que no se cambió. */
function quedoEnDuda(e: unknown): boolean {
  return !(e instanceof ErrorApi) || e.estado === 0 || (e.estado >= 500 && e.codigo !== "sesiones_no_cerradas");
}

/** Cambio de la propia contraseña de quien administra la plataforma. */
export function CambiarContrasena() {
  const reautenticar = useReautenticar();
  const titulo = useRef<HTMLHeadingElement>(null);
  const { actual, nueva, repetida, setActual, setNueva, setRepetida, campos, resultado, enviando, formulario, enviar } =
    useCambioContrasena({
      cambiar: cambiarContrasena,
      reautenticar,
      esCancelada: esAccionCancelada,
      esIncierto: quedoEnDuda,
      mensajeDeError: (e) => mensajeDeError(e, "No pudimos cambiar la contraseña. Probá de nuevo."),
    });

  // El enlace que trajo hasta acá ya no está: sin esto el foco quedaría en la página.
  useEffect(() => titulo.current?.focus(), []);

  // Mientras guarda, los campos quedan de solo lectura y no deshabilitados: así no pierden el foco.
  return (
    <section className="pantalla">
      <p className="volver">
        <Link to="/configuracion" state={DESDE_CONTRASENA} className="ui-enlace-suelto">
          ‹ Configuración
        </Link>
      </p>
      <h1 ref={titulo} tabIndex={-1}>
        Cambiar contraseña
      </h1>
      <p>
        Para cambiarla te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora. Al cambiarla,
        cerramos tus sesiones en los otros dispositivos.
      </p>
      <form ref={formulario} aria-label="Cambiar contraseña" onSubmit={(e) => void enviar(e)} noValidate>
        <div className="ui-tarjeta">
          <Campo
            etiqueta="Contraseña actual"
            error={campos["actual"]}
            type="password"
            autoComplete="current-password"
            maxLength={1024}
            value={actual}
            readOnly={enviando}
            onChange={(e) => setActual(e.target.value)}
          />
          <Campo
            etiqueta="Contraseña nueva"
            ayuda={TEXTO_POLITICA}
            error={campos["nueva"]}
            type="password"
            autoComplete="new-password"
            maxLength={1024}
            value={nueva}
            readOnly={enviando}
            onChange={(e) => setNueva(e.target.value)}
          />
          <Campo
            etiqueta="Repetí la contraseña nueva"
            error={campos["repetida"]}
            type="password"
            autoComplete="new-password"
            maxLength={1024}
            value={repetida}
            readOnly={enviando}
            onChange={(e) => setRepetida(e.target.value)}
          />
        </div>
        {resultado?.tipo === "error" && (
          <p data-resultado tabIndex={-1} role="alert">
            {resultado.mensaje}
          </p>
        )}
        {resultado?.tipo === "incierto" && (
          <div data-resultado tabIndex={-1} role="alert">
            <p>
              <strong>No sabemos si se guardó.</strong>
            </p>
            <p>Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.</p>
          </div>
        )}
        {resultado?.tipo === "cancelado" && (
          <p data-resultado tabIndex={-1} role="status">
            {TEXTO_CANCELADO}
          </p>
        )}
        {resultado?.tipo === "exito" && (
          <p data-resultado tabIndex={-1} role="status">
            {resultado.otrasSesionesCerradas
              ? "Listo, cambiaste tu contraseña. Cerramos tus otras sesiones: en tus otros dispositivos vas a tener que ingresar de nuevo. Esta sesión sigue abierta."
              : "Listo, cambiaste tu contraseña."}
          </p>
        )}
        <Boton type="submit" className="boton-ancho" aria-disabled={enviando}>
          {enviando ? "Cambiando…" : "Cambiar contraseña"}
        </Boton>
      </form>
    </section>
  );
}
