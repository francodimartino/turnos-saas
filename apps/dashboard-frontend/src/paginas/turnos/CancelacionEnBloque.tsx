import { useEffect, useRef, useState, type FormEvent } from "react";
import { cancelarPorEmail, type ResultadoCancelacionEnBloque } from "../../api/turnos";
import { ErrorApi } from "../../api/cliente";
import { useSesion } from "../../auth/SesionContext";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { usePermiso } from "../../compartido/usePermiso";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import {
  errorDeCampo,
  LARGO_MAXIMO_EMAIL,
  LARGO_MAXIMO_MOTIVO,
  MENSAJE_CANTIDAD_CAMBIO,
  MENSAJE_CANTIDAD_CAMBIO_A_CERO,
  MENSAJE_CANTIDAD_SIN_RECONTAR,
  MENSAJE_SIN_PERMISO,
  mensajeDeCancelacion,
  seCortoOFallo,
  validarEmail,
  validarMotivo,
  type EtapaError,
} from "./reglasCancelacion";
import "../../compartido/ajustes.css";
import "./cancelacion.css";

/** En qué paso está la pantalla: buscar el email, ver cuántos turnos hay, confirmar con motivo, o el resultado. */
type Fase =
  | { fase: "busqueda" }
  | { fase: "encontrados" | "confirmacion"; email: string; cantidad: number; tope: number }
  | { fase: "resultado"; email: string; resultado: ResultadoCancelacionEnBloque };

/** A dónde va el foco después del próximo render; `n` permite repetir el mismo destino. */
type Destino = "titulo" | "mensaje" | "email" | "motivo";

const turnos = (n: number) => `${n} ${n === 1 ? "turno" : "turnos"}`;

/** Cancelar de una vez los turnos futuros de un cliente por su email, en tres pasos: buscar, revisar y confirmar. */
export function CancelacionEnBloque() {
  const { estado } = useSesion();
  // Los dos hooks se llaman siempre: cambiar un turno pide además poder verlo.
  const puedeVer = usePermiso("view_bookings");
  const permitido = usePermiso("approve_bookings") && puedeVer;
  const [fase, setFase] = useState<Fase>({ fase: "busqueda" });
  const [email, setEmail] = useState("");
  const [motivo, setMotivo] = useState("");
  const [errorEmail, setErrorEmail] = useState<string | undefined>(undefined);
  const [errorMotivo, setErrorMotivo] = useState<string | undefined>(undefined);
  const [error, setError] = useState<{ texto: string; reintentable: boolean } | null>(null);
  const [enCurso, setEnCurso] = useState<EtapaError | null>(null);
  const [foco, setFoco] = useState<{ destino: Destino; n: number }>({ destino: "titulo", n: 0 });
  const bloqueado = useRef(false);
  // La confirmación quedó sin respuesta: de qué email, y cuántos turnos le quedaban al volver a mirar.
  const [sinSaber, setSinSaber] = useState<string | null>(null);
  const alMirar = useRef<{ cantidad: number; tope: number } | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const mensaje = useRef<HTMLParagraphElement>(null);
  const campoEmail = useRef<HTMLInputElement>(null);
  const campoMotivo = useRef<HTMLTextAreaElement>(null);

  // El foco pasa al título de cada paso, o al campo o mensaje del error: nunca queda en ningún lado.
  useEffect(() => {
    const destinos = { titulo, mensaje, email: campoEmail, motivo: campoMotivo };
    destinos[foco.destino].current?.focus();
  }, [foco, estado.estado]);

  const enfocar = (destino: Destino) => setFoco((f) => ({ destino, n: f.n + 1 }));

  if (estado.estado !== "activa") return null;

  if (!permitido) {
    return (
      <section className="ajustes cancelar-email">
        <VolverAHoy />
        <h1>Cancelar por email</h1>
        <p className="cancelar-email-aviso" role="alert">
          {MENSAJE_SIN_PERMISO}
        </p>
      </section>
    );
  }

  /** Cambia de paso: los errores del anterior no se ven en el nuevo. */
  function irA(nueva: Fase) {
    setFase(nueva);
    limpiarErrores();
    enfocar("titulo");
  }

  function limpiarErrores() {
    setError(null);
    setErrorEmail(undefined);
    setErrorMotivo(undefined);
  }

  /** Corre un pedido con candado: mientras no vuelve, no se puede mandar otro ni cambiar de paso. */
  async function ejecutar(etapa: EtapaError, accion: () => Promise<void>) {
    if (bloqueado.current) return;
    bloqueado.current = true;
    setEnCurso(etapa);
    limpiarErrores();
    try {
      await accion();
    } catch (e) {
      if (e instanceof ErrorApi && e.codigo === "cantidad_distinta") await recontar();
      // Pudo haberse cancelado: no se ofrece repetir, solo mirar cómo quedó.
      else if (etapa === "confirmacion" && seCortoOFallo(e) && fase.fase === "confirmacion") {
        alMirar.current = null;
        setSinSaber(fase.email);
      } else mostrarFallo(e, etapa);
    } finally {
      bloqueado.current = false;
      setEnCurso(null);
    }
  }

  function mostrarFallo(e: unknown, etapa: EtapaError) {
    const campo = errorDeCampo(e);
    const texto = mensajeDeCancelacion(e, etapa);
    if (campo === "email" && fase.fase === "busqueda") {
      setErrorEmail(texto);
      enfocar("email");
    } else if (campo === "motivo" && fase.fase === "confirmacion") {
      setErrorMotivo(texto);
      enfocar("motivo");
    } else {
      setError({ texto, reintentable: seCortoOFallo(e) });
      enfocar("mensaje");
    }
  }

  const contar = (correo: string) => cancelarPorEmail({ email: correo, confirmar: false });

  /** Tras un 409 vuelve a contar; el mensaje aparece cuando ya se ve la cantidad nueva. */
  async function recontar() {
    if (fase.fase !== "confirmacion") return;
    let texto = MENSAJE_CANTIDAD_SIN_RECONTAR;
    try {
      const { cantidad, tope } = await contar(fase.email);
      setFase({ fase: cantidad === 0 ? "encontrados" : "confirmacion", email: fase.email, cantidad, tope });
      texto = cantidad === 0 ? MENSAJE_CANTIDAD_CAMBIO_A_CERO : MENSAJE_CANTIDAD_CAMBIO;
    } catch {
      // No hay cantidad nueva para mostrar: queda el paso como estaba.
    }
    setError({ texto, reintentable: false });
    enfocar("mensaje");
  }

  function buscar(e?: FormEvent) {
    e?.preventDefault();
    const fallo = validarEmail(email);
    if (fallo !== null) {
      limpiarErrores();
      setErrorEmail(fallo);
      enfocar("email");
      return;
    }
    const correo = email.trim();
    void ejecutar("vista_previa", async () => {
      const { cantidad, tope } = await contar(correo);
      irA({ fase: "encontrados", email: correo, cantidad, tope });
    });
  }

  function confirmar(e: FormEvent) {
    e.preventDefault();
    if (fase.fase !== "confirmacion") return;
    const fallo = validarMotivo(motivo);
    if (fallo !== null) {
      limpiarErrores();
      setErrorMotivo(fallo);
      enfocar("motivo");
      return;
    }
    const { email: correo, cantidad } = fase;
    void ejecutar("confirmacion", async () => {
      const resultado = await cancelarPorEmail({
        email: correo,
        confirmar: true,
        cantidad_esperada: cantidad,
        motivo: motivo.trim(),
      });
      irA({ fase: "resultado", email: correo, resultado });
    });
  }

  function volverABuscar() {
    if (bloqueado.current) return;
    setMotivo("");
    irA({ fase: "busqueda" });
  }

  /** Quedaron turnos sin cancelar por el tope: se vuelve a contar y a confirmar (con el mismo motivo). */
  function seguir() {
    if (fase.fase !== "resultado") return;
    const correo = fase.email;
    void ejecutar("vista_previa", async () => {
      const { cantidad, tope } = await contar(correo);
      irA({ fase: cantidad === 0 ? "encontrados" : "confirmacion", email: correo, cantidad, tope });
    });
  }

  const cajaDeError = error !== null && (
    <p ref={mensaje} className="cancelar-email-aviso" role="alert" tabIndex={-1}>
      {error.texto}
    </p>
  );
  const ocupado = enCurso !== null;

  const duda = sinSaber !== null && (
    <NoSabemosSiSeGuardo
      alVer={async () => {
        alMirar.current = await contar(sinSaber);
      }}
      alVisto={() => {
        const visto = alMirar.current;
        setSinSaber(null);
        if (visto) irA({ fase: "encontrados", email: sinSaber, cantidad: visto.cantidad, tope: visto.tope });
        else irA({ fase: "busqueda" });
      }}
    />
  );

  if (fase.fase === "resultado") {
    const { canceladas, omitidas, restantes, turnos: hechos } = fase.resultado;
    const conProblemas = hechos.filter((t) => avisoDeResultado(t) !== null).length;
    const noSePudo = `${omitidas} no se ${omitidas === 1 ? "pudo" : "pudieron"} cancelar.`;
    return (
      <section className="ajustes cancelar-email">
        <VolverAHoy />
        <h1 ref={titulo} tabIndex={-1} aria-describedby="resumen-cancelacion">
          {canceladas === 0 ? "No se canceló ningún turno." : "Listo."}
        </h1>
        <p className="cancelar-email-dato">{fase.email}</p>
        <div
          id="resumen-cancelacion"
          className={omitidas > 0 || canceladas === 0 ? "cancelar-email-aviso" : "cancelar-email-exito"}
          role={omitidas > 0 ? "alert" : "status"}
        >
          <p>
            {[canceladas > 0 ? `Cancelamos ${turnos(canceladas)}.` : null, omitidas > 0 ? noSePudo : null]
              .filter((t) => t !== null)
              .join(" ") || "No había turnos para cancelar."}
          </p>
          {omitidas > 0 && <p>{omitidas === 1 ? "Cambió" : "Cambiaron"} de estado mientras tanto.</p>}
        </div>
        {conProblemas > 0 && (
          <p className="cancelar-email-aviso" role="alert">
            {conProblemas === 1
              ? "En 1 turno se canceló, pero no se pudo actualizar Google Calendar o avisar al cliente."
              : `En ${conProblemas} turnos se canceló, pero no se pudo actualizar Google Calendar o avisar al cliente.`}
          </p>
        )}
        {restantes > 0 && <p role="status">{restantes === 1 ? "Queda 1." : `Quedan ${restantes}.`}</p>}
        {cajaDeError}
        <div className="cancelar-email-botones">
          {restantes > 0 && (
            <Boton aria-disabled={ocupado} onClick={seguir}>
              {ocupado ? "Buscando…" : "Seguir con los que quedan"}
            </Boton>
          )}
          <Boton variante={restantes > 0 ? "contorno" : "primario"} aria-disabled={ocupado} onClick={volverABuscar}>
            Volver al inicio
          </Boton>
        </div>
      </section>
    );
  }

  const paso = fase.fase === "busqueda" ? 1 : fase.fase === "encontrados" ? 2 : 3;
  const encabezado = (texto: string) => (
    <h2 ref={titulo} tabIndex={-1} aria-describedby="paso-cancelacion">
      {texto}
    </h2>
  );

  return (
    <section className="ajustes cancelar-email">
      <VolverAHoy />
      <h1>Cancelar por email</h1>
      <p id="paso-cancelacion" className="cancelar-email-paso">
        Paso {paso} de 3
      </p>

      {fase.fase === "busqueda" && (
        <form onSubmit={buscar} noValidate role="search" aria-label="Buscar turnos por email">
          <div className="ajustes-tarjeta">
            {encabezado("¿De quién son los turnos?")}
            <Campo
              etiqueta="Email del cliente"
              error={errorEmail}
              ref={campoEmail}
              type="email"
              value={email}
              maxLength={LARGO_MAXIMO_EMAIL}
              readOnly={ocupado}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          {cajaDeError}
          <div className="cancelar-email-botones">
            {error?.reintentable === true && (
              <Boton
                variante="contorno"
                onClick={() => {
                  // El botón desaparece al reintentar: el foco no puede irse con él.
                  enfocar("titulo");
                  buscar();
                }}
              >
                Reintentar
              </Boton>
            )}
            <Boton type="submit" aria-disabled={ocupado}>
              {ocupado ? "Buscando…" : "Buscar turnos"}
            </Boton>
          </div>
        </form>
      )}

      {fase.fase === "encontrados" && (
        <>
          <div className="ajustes-tarjeta">
            {encabezado(
              fase.cantidad === 0
                ? "No tiene turnos futuros."
                : `Tiene ${fase.cantidad} ${fase.cantidad === 1 ? "turno futuro" : "turnos futuros"}`,
            )}
            <p className="cancelar-email-dato">{fase.email}</p>
            {fase.cantidad > fase.tope && (
              <p>
                Tiene {fase.cantidad}. Se cancelan {fase.tope} por vez.
              </p>
            )}
          </div>
          {cajaDeError}
          <div className="cancelar-email-botones">
            {fase.cantidad > 0 && <Boton onClick={() => irA({ ...fase, fase: "confirmacion" })}>Seguir</Boton>}
            <Boton variante="contorno" onClick={volverABuscar}>
              Volver
            </Boton>
          </div>
        </>
      )}

      {fase.fase === "confirmacion" && (
        <form onSubmit={confirmar} noValidate aria-label="Confirmar la cancelación">
          <div className="ajustes-tarjeta">
            {encabezado(`Vas a cancelar ${turnos(Math.min(fase.cantidad, fase.tope))}`)}
            <p className="cancelar-email-dato">{fase.email}</p>
            {fase.cantidad > fase.tope && <p>Son los más próximos.</p>}
            <Etiquetado etiqueta="Motivo" ayuda="Obligatorio." error={errorMotivo}>
              {(atributos) => (
                <textarea
                  {...atributos}
                  ref={campoMotivo}
                  className="ui-control"
                  rows={2}
                  value={motivo}
                  maxLength={LARGO_MAXIMO_MOTIVO}
                  readOnly={ocupado}
                  onChange={(e) => setMotivo(e.target.value)}
                />
              )}
            </Etiquetado>
          </div>
          <div className="cancelar-email-irreversible">
            <p>
              <strong>No se puede deshacer.</strong>
            </p>
            <p>Se le manda el aviso de cancelación al cliente.</p>
          </div>
          {cajaDeError}
          <div className="cancelar-email-botones">
            <Boton type="submit" aria-disabled={ocupado}>
              {ocupado ? "Cancelando…" : `Cancelar ${turnos(Math.min(fase.cantidad, fase.tope))}`}
            </Boton>
            <Boton
              variante="contorno"
              aria-disabled={ocupado}
              onClick={() => {
                if (!bloqueado.current) irA({ ...fase, fase: "encontrados" });
              }}
            >
              Volver
            </Boton>
          </div>
        </form>
      )}
      {duda}
    </section>
  );
}
