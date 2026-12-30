import { useEffect, useRef, useState, type FormEvent } from "react";
import { cancelarPorEmail, type ResultadoCancelacionEnBloque } from "../../api/turnos";
import { ErrorApi } from "../../api/cliente";
import { usePermiso } from "../../compartido/usePermiso";
import { useSesion } from "../../auth/SesionContext";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import {
  LARGO_MAXIMO_EMAIL,
  LARGO_MAXIMO_MOTIVO,
  mensajeDeCancelacion,
  validarEmail,
  validarMotivo,
  type EtapaError,
} from "./reglasCancelacion";

/** Lo que sabe la pantalla: buscando el email, confirmando una cantidad vista, o mostrando el resultado. */
type Fase =
  | { fase: "busqueda" }
  | { fase: "confirmacion"; email: string; cantidad: number; tope: number }
  | { fase: "resultado"; email: string; resultado: ResultadoCancelacionEnBloque };

function plural(n: number, uno: string, varios: string): string {
  return `${n} ${n === 1 ? uno : varios}`;
}

/** Cancelar de una vez los turnos futuros de un cliente por su email: vista previa, confirmación con motivo y resultado. */
export function CancelacionEnBloque() {
  const { estado } = useSesion();
  const permitido = usePermiso("approve_bookings");
  const [fase, setFase] = useState<Fase>({ fase: "busqueda" });
  const [email, setEmail] = useState("");
  const [motivo, setMotivo] = useState("");
  const [errorEmail, setErrorEmail] = useState<string | null>(null);
  const [errorMotivo, setErrorMotivo] = useState<string | null>(null);
  const [errorGeneral, setErrorGeneral] = useState<string | null>(null);
  const [enCurso, setEnCurso] = useState(false);
  const bloqueado = useRef(false);
  const titulo = useRef<HTMLHeadingElement>(null);
  const campoEmail = useRef<HTMLInputElement>(null);
  const campoMotivo = useRef<HTMLTextAreaElement>(null);

  // Al cambiar de fase el foco pasa al encabezado de la nueva vista: quien usa lector de pantalla o teclado sabe dónde quedó.
  const clave = fase.fase;
  useEffect(() => {
    titulo.current?.focus();
  }, [clave]);

  if (estado.estado !== "activa") return null;
  if (!permitido) {
    return (
      <section>
        <h2>Cancelar turnos por email</h2>
        <p role="alert">No tenés permiso para cancelar turnos en bloque.</p>
      </section>
    );
  }

  /** Corre una llamada con candado: un segundo envío antes de que vuelva el primero se ignora. */
  async function ejecutar(etapa: EtapaError, accion: () => Promise<void>) {
    if (bloqueado.current) return;
    bloqueado.current = true;
    setEnCurso(true);
    setErrorGeneral(null);
    try {
      await accion();
    } catch (e) {
      setErrorGeneral(mensajeDeCancelacion(e, etapa));
      if (e instanceof ErrorApi && e.codigo === "cantidad_distinta") await recontar();
    } finally {
      bloqueado.current = false;
      setEnCurso(false);
    }
  }

  async function verPrevia(correo: string) {
    const r = await cancelarPorEmail({ email: correo, confirmar: false });
    setFase({ fase: "confirmacion", email: correo, cantidad: r.cantidad, tope: r.tope });
  }

  /** Tras un 409 vuelve a pedir la vista previa para mostrar la cantidad nueva (el mensaje de error queda). */
  async function recontar() {
    if (fase.fase !== "confirmacion") return;
    try {
      await verPrevia(fase.email);
    } catch {
      // Queda el mensaje del 409: la persona puede volver a buscar.
    }
  }

  function buscar(e: FormEvent) {
    e.preventDefault();
    const fallo = validarEmail(email);
    setErrorEmail(fallo);
    if (fallo !== null) {
      campoEmail.current?.focus();
      return;
    }
    setErrorMotivo(null);
    void ejecutar("vista_previa", () => verPrevia(email.trim()));
  }

  function confirmar(e: FormEvent) {
    e.preventDefault();
    if (fase.fase !== "confirmacion") return;
    const fallo = validarMotivo(motivo);
    setErrorMotivo(fallo);
    if (fallo !== null) {
      campoMotivo.current?.focus();
      return;
    }
    const { email: correo, cantidad } = fase;
    void ejecutar("confirmacion", async () => {
      const r = await cancelarPorEmail({
        email: correo,
        confirmar: true,
        cantidad_esperada: cantidad,
        motivo: motivo.trim(),
      });
      setFase({ fase: "resultado", email: correo, resultado: r });
    });
  }

  function volverABuscar() {
    setFase({ fase: "busqueda" });
    setMotivo("");
    setErrorGeneral(null);
    setErrorMotivo(null);
  }

  /** Quedaron turnos sin cancelar por el tope: se vuelve a contar y a confirmar (con el mismo motivo). */
  function seguir() {
    if (fase.fase !== "resultado") return;
    const correo = fase.email;
    void ejecutar("vista_previa", () => verPrevia(correo));
  }

  const errorEnPantalla = errorGeneral !== null && <p role="alert">{errorGeneral}</p>;

  if (fase.fase === "resultado") {
    const { resultado } = fase;
    const conProblemas = resultado.turnos.filter((t) => avisoDeResultado(t) !== null).length;
    return (
      <section>
        <h2 ref={titulo} tabIndex={-1}>
          Resultado de la cancelación
        </h2>
        <p role="status">
          {resultado.canceladas === 0
            ? "No se canceló ningún turno."
            : `Se ${resultado.canceladas === 1 ? "canceló" : "cancelaron"} ${plural(resultado.canceladas, "turno", "turnos")} de ${fase.email}.`}
          {resultado.omitidas > 0 &&
            ` ${plural(resultado.omitidas, "turno cambió", "turnos cambiaron")} de estado mientras tanto y no se ${resultado.omitidas === 1 ? "canceló" : "cancelaron"}.`}
        </p>
        {conProblemas > 0 && (
          <p role="alert">
            {conProblemas === 1
              ? "En 1 turno se canceló, pero no se pudo actualizar Google Calendar o avisar al cliente."
              : `En ${conProblemas} turnos se canceló, pero no se pudo actualizar Google Calendar o avisar al cliente.`}
          </p>
        )}
        {resultado.restantes > 0 && (
          <p role="status">
            Cada pedido cancela hasta {resultado.tope} turnos: quedan {plural(resultado.restantes, "turno", "turnos")} sin
            cancelar.
          </p>
        )}
        {errorEnPantalla}
        <div className="acciones">
          {resultado.restantes > 0 && (
            <button type="button" disabled={enCurso} onClick={seguir}>
              Seguir con los {resultado.restantes} restantes
            </button>
          )}
          <button type="button" disabled={enCurso} onClick={volverABuscar}>
            Buscar otro email
          </button>
        </div>
      </section>
    );
  }

  if (fase.fase === "confirmacion") {
    const { cantidad, tope } = fase;
    const aCancelar = Math.min(cantidad, tope);
    return (
      <section>
        <h2 ref={titulo} tabIndex={-1}>
          Cancelar turnos por email
        </h2>
        {cantidad === 0 ? (
          <p role="status">{fase.email} no tiene turnos futuros para cancelar.</p>
        ) : (
          <form onSubmit={confirmar} noValidate aria-label="Confirmar la cancelación">
            <p role="status">
              {fase.email} tiene {plural(cantidad, "turno futuro", "turnos futuros")}.{" "}
              {cantidad > tope
                ? `Se cancelarán los ${tope} más próximos; después podrás seguir con el resto.`
                : `Se ${cantidad === 1 ? "cancelará" : "cancelarán"} ${cantidad === 1 ? "ese turno" : "todos"}.`}{" "}
              Cada cliente recibirá el aviso de cancelación y la acción no se puede deshacer.
            </p>
            <label>
              Motivo de la cancelación
              <textarea
                ref={campoMotivo}
                value={motivo}
                maxLength={LARGO_MAXIMO_MOTIVO}
                aria-invalid={errorMotivo !== null}
                aria-describedby={errorMotivo !== null ? "error-motivo" : undefined}
                onChange={(e) => setMotivo(e.target.value)}
              />
            </label>
            {errorMotivo !== null && (
              <p id="error-motivo" role="alert">
                {errorMotivo}
              </p>
            )}
            {errorEnPantalla}
            <div className="acciones">
              <button type="submit" disabled={enCurso}>
                Cancelar {plural(aCancelar, "turno", "turnos")}
              </button>
              <button type="button" disabled={enCurso} onClick={volverABuscar}>
                Volver
              </button>
            </div>
          </form>
        )}
        {cantidad === 0 && (
          <>
            {errorEnPantalla}
            <button type="button" onClick={volverABuscar}>
              Buscar otro email
            </button>
          </>
        )}
      </section>
    );
  }

  return (
    <section>
      <h2 ref={titulo} tabIndex={-1}>
        Cancelar turnos por email
      </h2>
      <p>
        Buscá los turnos futuros de un cliente por su email. Antes de cancelar vas a ver cuántos son y vas a tener que
        confirmar con un motivo.
      </p>
      <form onSubmit={buscar} noValidate role="search" aria-label="Buscar turnos por email">
        <label>
          Email del cliente
          <input
            ref={campoEmail}
            type="email"
            value={email}
            maxLength={LARGO_MAXIMO_EMAIL}
            aria-invalid={errorEmail !== null}
            aria-describedby={errorEmail !== null ? "error-email" : undefined}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        {errorEmail !== null && (
          <p id="error-email" role="alert">
            {errorEmail}
          </p>
        )}
        {errorEnPantalla}
        <button type="submit" disabled={enCurso}>
          Buscar turnos
        </button>
      </form>
    </section>
  );
}
