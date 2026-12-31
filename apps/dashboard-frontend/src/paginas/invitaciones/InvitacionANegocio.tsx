import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { aceptarInvitacionPendiente, refrescarSesion } from "../../api/auth";
import { cambiandoseDeSesion, contarSesiones, ErrorApi } from "../../api/cliente";
import { esIdDeInvitacion, olvidarInvitacion, recordarInvitacion } from "../../auth/invitacionPendiente";
import { useSesion } from "../../auth/SesionContext";
import { Entrada } from "../../compartido/Entrada";
import { Boton } from "../../compartido/ui/Boton";
import { mensajeDeError } from "../../compartido/WidgetTurnstile";

const NO_DISPONIBLE = "Esta invitación no está disponible para tu cuenta. Pedí que te inviten de nuevo.";

/**
 * Destino del email que invita a una cuenta ya confirmada (`/invitaciones/{id}`). Al aceptar, se renueva el token y
 * se entra al negocio. Sin sesión se ingresa primero y la invitación se retoma sola.
 */
export function InvitacionANegocio() {
  const { invitacionId } = useParams();
  const { estado, entrar, salir } = useSesion();
  const navegar = useNavigate();
  const vieneDeIngresar = (useLocation().state as { ingreso?: boolean } | null)?.ingreso === true;
  const [error, setError] = useState<string | null>(null);
  const [noDisponible, setNoDisponible] = useState(!esIdDeInvitacion(invitacionId));
  const [enviando, setEnviando] = useState(false);
  /** Negocio del que la cuenta ya era parte: se dice y se entra recién cuando lo pide. */
  const [yaEraParte, setYaEraParte] = useState<string | null>(null);
  const irAlPanel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (yaEraParte !== null) irAlPanel.current?.focus();
  }, [yaEraParte]);
  const retomada = useRef(false);
  /** Negocio de la invitación ya aceptada: si falla lo que sigue, reintentar no la vuelve a aceptar. */
  const aceptada = useRef<Awaited<ReturnType<typeof aceptarInvitacionPendiente>> | null>(null);
  /** Una respuesta que llega con la pantalla ya cerrada no anota la invitación ni lleva a otro lado. */
  const abierta = useRef(true);
  useEffect(() => {
    abierta.current = true;
    return () => {
      abierta.current = false;
    };
  }, []);

  const irAIngresar = useCallback(
    (id: string) => {
      recordarInvitacion(id);
      navegar("/login");
    },
    [navegar],
  );

  const entrarAlNegocio = useCallback(
    async (tenantId: string) => {
      const resultado = await entrar(tenantId, () => navegar("/", { replace: true }));
      if (resultado !== "ok") navegar(resultado);
    },
    [entrar, navegar],
  );

  const aceptar = useCallback(async () => {
    if (!esIdDeInvitacion(invitacionId)) return;
    setError(null);
    setEnviando(true);
    const sesion = contarSesiones();
    try {
      const invitacion = aceptada.current ?? (await aceptarInvitacionPendiente(invitacionId));
      aceptada.current = invitacion;
      olvidarInvitacion();
      await refrescarSesion();
      // Con una salida o un ingreso en el medio no se sigue: lo que falta era de quien la aceptó.
      if (contarSesiones() !== sesion || cambiandoseDeSesion()) {
        aceptada.current = null;
        setEnviando(false);
        return;
      }
      if (invitacion.ya_era_parte) {
        setYaEraParte(invitacion.tenant_id);
        setEnviando(false);
        return;
      }
      await entrarAlNegocio(invitacion.tenant_id);
    } catch (e) {
      if (!abierta.current) return;
      if (e instanceof ErrorApi && e.codigo === "sesion_cambiada") {
        aceptada.current = null;
        setEnviando(false);
        return;
      }
      // Sin sesión, o con una que todavía no pasó el segundo factor: el login resuelve las dos cosas.
      if (e instanceof ErrorApi && (e.estado === 401 || e.codigo === "mfa_requerida")) {
        irAIngresar(invitacionId);
        return;
      }
      if (e instanceof ErrorApi && e.codigo === "invitacion_no_encontrada") {
        olvidarInvitacion();
        setNoDisponible(true);
      } else setError(mensajeDeError(e, "No pudimos aceptar la invitación. Probá de nuevo."));
      setEnviando(false);
    }
  }, [entrarAlNegocio, invitacionId, irAIngresar]);

  async function verElPanel(tenantId: string) {
    setError(null);
    setEnviando(true);
    try {
      await entrarAlNegocio(tenantId);
    } catch (e) {
      if (!abierta.current) return;
      setError(mensajeDeError(e, "No pudimos entrar al panel. Probá de nuevo."));
      setEnviando(false);
    }
  }

  // Quien ingresó para aceptarla no tiene que volver a tocar el botón.
  useEffect(() => {
    if (!vieneDeIngresar || retomada.current || estado.estado === "cargando") return;
    retomada.current = true;
    void aceptar();
  }, [aceptar, estado.estado, vieneDeIngresar]);

  async function cambiarDeCuenta() {
    await salir().catch(() => undefined);
    if (esIdDeInvitacion(invitacionId)) irAIngresar(invitacionId);
  }

  const conSesion = estado.estado === "activa" || estado.estado === "eligiendo" || estado.estado === "sin_acceso";

  return (
    <Entrada titulo="Te invitaron.">
      {noDisponible ? (
        <>
          <p role="alert">{NO_DISPONIBLE}</p>
          {esIdDeInvitacion(invitacionId) && <Boton onClick={() => void cambiarDeCuenta()}>Ingresar con otra cuenta</Boton>}
          <p className="entrada-pie">
            <Link className="ui-enlace-suelto" to="/">
              Ir al panel
            </Link>
          </p>
        </>
      ) : yaEraParte !== null ? (
        <>
          <p role="status">Ya sos parte de este equipo.</p>
          {error && <p role="alert">{error}</p>}
          {/* `aria-disabled`, no `disabled`: mientras entra conserva el foco. */}
          <Boton
            ref={irAlPanel}
            aria-disabled={enviando}
            onClick={() => {
              if (!enviando) void verElPanel(yaEraParte);
            }}
          >
            Ir al panel
          </Boton>
        </>
      ) : (
        <>
          <p>Te invitaron a sumarte al equipo de un negocio con tu cuenta.</p>
          {estado.estado === "anonima" && <p>Si hace falta, primero te vamos a pedir tu email y tu contraseña.</p>}
          {error && <p role="alert">{error}</p>}
          <Boton disabled={enviando || estado.estado === "cargando"} onClick={() => void aceptar()}>
            {enviando ? "Aceptando…" : "Aceptar invitación"}
          </Boton>
          {conSesion && (
            <p className="entrada-pie">
              <button
                type="button"
                className="entrada-enlace ui-enlace-suelto"
                disabled={enviando}
                onClick={() => void cambiarDeCuenta()}
              >
                No soy yo
              </button>
            </p>
          )}
        </>
      )}
    </Entrada>
  );
}
