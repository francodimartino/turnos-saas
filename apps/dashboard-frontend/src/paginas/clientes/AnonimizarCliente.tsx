import { useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import { anonimizarCliente, type Cliente, type ResultadoAnonimizar } from "../../api/clientes";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { useSesion } from "../../auth/SesionContext";
import { erroresDeApi } from "../../compartido/errores";
import { Hoja } from "../../compartido/ui/Hoja";
import { fallaAlGuardar } from "./estadosClientes";
import { useFocoEnElError } from "./useFocoEnElError";

/** Palabra que hay que escribir para confirmar: anonimizar no se puede deshacer. */
export const PALABRA_CONFIRMACION = "ANONIMIZAR";

/** Sin respuesta o con una falla del servidor no se sabe si se aplicó: repetirlo no hace daño (es idempotente). */
export const MENSAJE_ANONIMIZAR_SIN_CONFIRMAR =
  "No pudimos confirmar si la ficha se anonimizó. Revisá la lista antes de probar de nuevo.";

interface Props {
  cliente: Cliente;
  alAnonimizar: (resultado: ResultadoAnonimizar) => void;
  /** Al cerrar tras un intento sin confirmar: hay que volver a pedir la ficha y la lista. */
  alDudar: () => void;
}

function avisoCalendario(r: ResultadoAnonimizar): string | null {
  const { calendario } = r;
  if (calendario.estado === "error") {
    return "El cliente se anonimizó, pero no pudimos terminar de limpiar sus turnos de Google Calendar. Quedó registrado para revisarlo.";
  }
  if ((calendario.no_limpiados ?? 0) > 0) {
    return `El cliente se anonimizó, pero ${calendario.no_limpiados} de ${calendario.eventos} evento(s) de Google Calendar no se pudieron limpiar. Quedó registrado para revisarlo.`;
  }
  return null;
}

/** Mensaje tras anonimizar; vive en la lista, a la que se vuelve, y toma el foco porque la ficha ya no está. */
export function AvisoAnonimizado({ resultado }: { resultado: ResultadoAnonimizar }) {
  const aviso = avisoCalendario(resultado);
  const caja = useRef<HTMLDivElement>(null);
  useEffect(() => caja.current?.focus(), []);
  return (
    <div ref={caja} className="clientes-aviso" tabIndex={-1}>
      <p role="status">Ficha anonimizada.</p>
      {aviso && <p role="alert">{aviso}</p>}
    </div>
  );
}

/** Derecho al olvido: explica qué pasa, exige escribir una palabra y recién ahí llama al backend. */
export function AnonimizarCliente({ cliente, alAnonimizar, alDudar }: Props) {
  const [abierto, setAbierto] = useState(false);
  const dudoso = useRef(false);
  const [texto, setTexto] = useState("");
  const [contrasena, setContrasena] = useState("");
  const { estado } = useSesion();
  // Quien no tiene segundo factor (staff en `aal1`) confirma con su contraseña actual; el resto, con un código TOTP.
  const pideContrasena = estado.estado === "activa" && !estado.sesion.isOwner && estado.sesion.aal !== "aal2";
  const [trabajando, setTrabajando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorDeContrasena, setErrorDeContrasena] = useState<{ texto: string } | null>(null);
  const formulario = useFocoEnElError<HTMLFormElement>(errorDeContrasena);
  const reautenticar = useReautenticar();

  async function confirmar() {
    setTrabajando(true);
    setError(null);
    setErrorDeContrasena(null);
    try {
      const r = await reautenticar(() => anonimizarCliente(cliente.id, pideContrasena ? contrasena : undefined));
      setContrasena("");
      setTexto("");
      setAbierto(false);
      dudoso.current = false;
      alAnonimizar(r);
    } catch (e) {
      // Cancelar el código no es un error: no se anonimizó nada y la confirmación sigue abierta.
      if (esAccionCancelada(e)) setError(null);
      else if (e instanceof ErrorApi && e.codigo === "contrasena_actual_incorrecta") {
        setErrorDeContrasena({ texto: "La contraseña actual no es correcta." });
      } else if (fallaAlGuardar(e)) {
        dudoso.current = true;
        setError(MENSAJE_ANONIMIZAR_SIN_CONFIRMAR);
      } else setError(erroresDeApi(e).general ?? "No se pudo anonimizar");
    }
    setTrabajando(false);
  }

  /** Cancelar no deja nada escrito: en una PC compartida, quien reabra el panel no confirma con un clic. */
  function cancelar() {
    setTexto("");
    setContrasena("");
    setError(null);
    setErrorDeContrasena(null);
    setAbierto(false);
    if (dudoso.current) alDudar();
    dudoso.current = false;
  }

  const coincide = texto.trim() === PALABRA_CONFIRMACION && (!pideContrasena || contrasena !== "");
  return (
    <>
      <button type="button" className="clientes-enlace" onClick={() => setAbierto(true)}>
        Anonimizar ficha
      </button>
      {abierto && (
        <Hoja
          titulo={`¿Anonimizar a ${cliente.name ?? "este cliente"}?`}
          textoCerrar="Volver"
          alCerrar={cancelar}
          bloqueada={trabajando}
        >
          <div className="clientes-en-hoja">
            <p className="clientes-advertencia">Se borran sus datos para siempre. No se puede deshacer.</p>
            <ul className="clientes-consecuencias">
              <li>Se borran el nombre, el teléfono y los datos adicionales, y ya no se podrá saber quién es.</li>
              <li>Los turnos futuros que estén pendientes de aprobación se cancelan y liberan el horario.</li>
              <li>
                Los turnos ya confirmados y los pasados se conservan en el historial, pero se muestran sin cliente
                identificable.
              </li>
              <li>Los eventos de sus turnos se quitan de Google Calendar.</li>
            </ul>
            <form
              className="clientes-formulario"
              ref={formulario}
              aria-label="Confirmar anonimización"
              onSubmit={(e) => {
                e.preventDefault();
                if (coincide && !trabajando) void confirmar();
              }}
            >
              <div className="campo">
                <label htmlFor="confirmacion-anonimizar">Escribí {PALABRA_CONFIRMACION} para confirmar</label>
                <input
                  id="confirmacion-anonimizar"
                  value={texto}
                  autoComplete="off"
                  onChange={(e) => setTexto(e.target.value)}
                />
              </div>
              {pideContrasena && (
                <div className="campo">
                  <label htmlFor="contrasena-anonimizar">Tu contraseña actual (para confirmar que sos vos)</label>
                  <input
                    id="contrasena-anonimizar"
                    type="password"
                    autoComplete="current-password"
                    maxLength={1024}
                    value={contrasena}
                    aria-invalid={errorDeContrasena !== null}
                    aria-describedby={errorDeContrasena ? "error-contrasena-anonimizar" : undefined}
                    onChange={(e) => setContrasena(e.target.value)}
                  />
                  {errorDeContrasena && (
                    <p id="error-contrasena-anonimizar" role="alert">
                      {errorDeContrasena.texto}
                    </p>
                  )}
                </div>
              )}
              {error && <p role="alert">{error}</p>}
              <button type="submit" className="clientes-primario" disabled={!coincide || trabajando}>
                {trabajando ? "Anonimizando…" : "Anonimizar ficha"}
              </button>
            </form>
          </div>
        </Hoja>
      )}
    </>
  );
}
