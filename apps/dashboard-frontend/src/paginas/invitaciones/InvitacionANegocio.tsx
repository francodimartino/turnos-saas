import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { aceptarInvitacionPendiente, listarNegocios, refrescarSesion } from "../../api/auth";
import { cambiandoseDeSesion, contarReemplazos, contarSesiones, ErrorApi } from "../../api/cliente";
import { esIdDeInvitacion, olvidarInvitacion, recordarInvitacion } from "../../auth/invitacionPendiente";
import { useSesion } from "../../auth/SesionContext";
import { Entrada } from "../../compartido/Entrada";
import { Boton } from "../../compartido/ui/Boton";
import { useSinSaber } from "../../compartido/useSinSaber";
import { mensajeDeError } from "../../compartido/WidgetTurnstile";

const NO_DISPONIBLE = "Esta invitación no está disponible para tu cuenta. Pedí que te inviten de nuevo.";

/**
 * Destino del email que invita a una cuenta ya confirmada (`/invitaciones/{id}`). Al aceptar, se renueva el token y
 * se entra al negocio. Sin sesión se ingresa primero y la invitación se retoma sola.
 */
export function InvitacionANegocio() {
  const { invitacionId } = useParams();
  const { estado, negocios, entrar, salir } = useSesion();
  const { preguntar, hoja } = useSinSaber();
  const navegar = useNavigate();
  const vieneDeIngresar = (useLocation().state as { ingreso?: boolean } | null)?.ingreso === true;
  const [error, setError] = useState<string | null>(null);
  const [noDisponible, setNoDisponible] = useState(!esIdDeInvitacion(invitacionId));
  const [enviando, setEnviando] = useState(false);
  /**
   * Negocio del que la cuenta ya era parte: se dice y se entra recién cuando lo pide. Va con la sesión en la que se
   * aceptó: si cambia la persona, vence o se cierra, se descarta.
   */
  const [yaEraParte, setYaEraParte] = useState<{ negocio: string; sesion: number } | null>(null);
  const irAlPanel = useRef<HTMLButtonElement>(null);
  const botonAceptar = useRef<HTMLButtonElement>(null);
  const descartado = useRef(false);
  useEffect(() => {
    if (yaEraParte !== null) irAlPanel.current?.focus();
  }, [yaEraParte]);
  const descartar = useCallback(() => {
    descartado.current = true;
    setYaEraParte(null);
    setError(null);
    setEnviando(false);
  }, []);
  // Sin dependencias: la sesión cambia fuera de React y lo que se ve es el redibujo que provoca.
  useEffect(() => {
    if (yaEraParte !== null) {
      if (yaEraParte.sesion !== contarSesiones()) descartar();
      return;
    }
    // El botón que tenía el foco ya no está: pasa al de aceptar apenas aparece.
    const boton = botonAceptar.current;
    if (!descartado.current || !boton) return;
    descartado.current = false;
    if (document.activeElement === document.body) boton.focus();
  });
  const retomada = useRef(false);
  /**
   * Negocio de la invitación ya aceptada: si falla lo que sigue, reintentar no la vuelve a aceptar. Va con la sesión
   * en la que se aceptó: en otra (otra persona, o vencida) no vale.
   */
  const aceptada = useRef<{ negocio: string; sesion: number; yaEraParte: boolean } | null>(null);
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

  const aceptar = useCallback(async function intentar() {
    if (!esIdDeInvitacion(invitacionId)) return;
    setError(null);
    setEnviando(true);
    const sesion = contarSesiones();
    const reemplazos = contarReemplazos();
    if (aceptada.current?.sesion !== sesion) aceptada.current = null;
    try {
      if (!aceptada.current) {
        const r = await aceptarInvitacionPendiente(invitacionId);
        aceptada.current = { negocio: r.tenant_id, sesion, yaEraParte: r.ya_era_parte };
      }
      const { negocio: tenant_id, yaEraParte: yaEra } = aceptada.current;
      olvidarInvitacion();
      await refrescarSesion();
      // Con una salida o un ingreso en el medio no se sigue: lo que falta era de quien la aceptó.
      if (contarSesiones() !== sesion || cambiandoseDeSesion()) {
        setEnviando(false);
        return;
      }
      if (yaEra) {
        setYaEraParte({ negocio: tenant_id, sesion });
        setEnviando(false);
        return;
      }
      const resultado = await entrar(tenant_id, () => navegar("/", { replace: true }));
      if (resultado !== "ok") navegar(resultado);
    } catch (e) {
      if (!abierta.current) return;
      // La sesión pasó a ser otra (no es lo mismo que vencida): ni el error ni la invitación son de quien está ahora.
      const reemplazada = contarReemplazos() !== reemplazos || cambiandoseDeSesion();
      if (reemplazada || (e instanceof ErrorApi && e.codigo === "sesion_cambiada")) {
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
      } else {
        // Sin saber si quedó aceptada: el negocio que aparezca en la lista y antes no estaba es el de la invitación.
        // Sin lista y sin un negocio activo, la cuenta todavía no tenía ninguno.
        const sinNegocio = estado.estado === "anonima" || estado.estado === "sin_acceso";
        const antes = negocios?.map((n) => n.id) ?? (sinNegocio ? [] : undefined);
        const releer = async () => {
          if (aceptada.current) return;
          const nuevo = (await listarNegocios()).find((n) => antes && !antes.includes(n.id));
          if (nuevo) aceptada.current = { negocio: nuevo.id, sesion, yaEraParte: false };
        };
        const seguir = () => {
          // Si la sesión ya no es la del intento, no se retoma nada por cuenta propia.
          if (aceptada.current?.sesion === contarSesiones()) void intentar();
        };
        if (!preguntar(e, releer, seguir)) setError(mensajeDeError(e, "No pudimos aceptar la invitación. Probá de nuevo."));
      }
      setEnviando(false);
    }
  }, [entrar, invitacionId, irAIngresar, navegar, negocios, estado.estado, preguntar]);

  async function verElPanel({ negocio, sesion }: { negocio: string; sesion: number }) {
    // Puede haber cambiado sin que la pantalla se redibujara.
    if (contarSesiones() !== sesion) return descartar();
    setError(null);
    setEnviando(true);
    try {
      const resultado = await entrar(negocio, () => navegar("/", { replace: true }));
      if (resultado !== "ok") navegar(resultado);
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
      {hoja}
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
            data-foco-de-respaldo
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
          {/*
            Mientras carga la sesión o acepta, `aria-disabled` y no `disabled`: el navegador le quita el foco a un botón
            deshabilitado, y la pregunta de «No sabemos si se guardó» no tendría a dónde devolverlo. Es también el respaldo del foco cuando la
            aceptación arrancó sola, sin que nadie lo tocara.
          */}
          <Boton
            ref={botonAceptar}
            data-foco-de-respaldo
            aria-disabled={enviando || estado.estado === "cargando"}
            onClick={() => {
              if (!enviando && estado.estado !== "cargando") void aceptar();
            }}
          >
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
