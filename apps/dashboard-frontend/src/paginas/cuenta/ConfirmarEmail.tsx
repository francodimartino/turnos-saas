import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { obtenerSesion } from "../../api/auth";
import { confirmarCambioEmail } from "../../api/cuenta";
import { ErrorApi } from "../../api/cliente";
import { DemasiadosPedidos } from "../../auth/DemasiadosPedidos";
import { useSesion } from "../../auth/SesionContext";
import { SinConexion } from "../../auth/SinConexion";
import { ListaDeNegocios } from "../../compartido/ListaDeNegocios";
import { mensajeDeCuenta } from "../../compartido/mensajesCuenta";
import { useSinSaber } from "../../compartido/useSinSaber";

type Resultado =
  | { tipo: "exito"; otrasSesionesCerradas: boolean }
  | { tipo: "error"; mensaje: string };

/** Token del fragmento `#token=...` (nunca viaja al servidor al abrir el enlace). null si falta o está vacío. */
export function tokenDelFragmento(fragmento: string): string | null {
  const token = new URLSearchParams(fragmento.replace(/^#/, "")).get("token");
  return token === null || token.trim() === "" ? null : token.trim();
}

/** Errores que ya no se arreglan reintentando con el mismo enlace: el token deja de servir. */
function esDefinitivo(e: unknown): boolean {
  return e instanceof ErrorApi && (e.estado === 400 || e.estado === 409 || e.estado === 422);
}

/**
 * Destino del enlace del email nuevo (`/cuenta/confirmar-email#token=...`). Lee el token del fragmento, lo saca de la
 * URL enseguida y lo guarda solo en memoria: nunca se muestra, ni se escribe en logs, ni queda en el historial.
 */
export function ConfirmarEmail() {
  const { estado, negocios, entrar } = useSesion();
  const navegar = useNavigate();
  const duda = useSinSaber();
  // La lectura es pura (sirve para el doble render de desarrollo); el fragmento se limpia en el efecto.
  const [token, setToken] = useState<string | null>(() => tokenDelFragmento(window.location.hash));
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const [destinoMfa, setDestinoMfa] = useState<string | null>(null);

  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }, []);

  async function confirmar() {
    if (enCurso.current || token === null) return;
    enCurso.current = true;
    setEnviando(true);
    setResultado(null);
    try {
      const r = await confirmarCambioEmail(token);
      setToken(null);
      setResultado({ tipo: "exito", otrasSesionesCerradas: r.otras_sesiones_cerradas });
    } catch (err) {
      if (esDefinitivo(err)) setToken(null);
      if (!duda.preguntar(err, obtenerSesion, () => navegar("/cuenta"))) {
        setResultado({ tipo: "error", mensaje: mensajeDeCuenta(err, "No pudimos cambiar el email. Probá de nuevo en un rato.") });
      }
    } finally {
      enCurso.current = false;
      setEnviando(false);
    }
  }

  async function elegir(id: string) {
    setResultado(null);
    setDestinoMfa(null);
    try {
      const entrada = await entrar(id);
      // Ir solo a verificar perdería el enlace, que vive en la memoria de esta pantalla: se explica y decide la persona.
      if (entrada !== "ok") setDestinoMfa(entrada);
    } catch (err) {
      setResultado({ tipo: "error", mensaje: mensajeDeCuenta(err, "No pudimos entrar a ese negocio. Probá de nuevo.") });
    }
  }

  const titulo = <h1>Confirmar cambio de email</h1>;

  if (estado.estado === "cargando") {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="status">Cargando…</p>
      </main>
    );
  }

  // No es "sin sesión": mandar al ingreso perdería el enlace. La pantalla sigue montada y lo conserva al reintentar.
  if (estado.estado === "limitada") return <DemasiadosPedidos limite={estado} />;
  if (estado.estado === "sin_conexion") return <SinConexion />;

  // Con varios negocios hay que elegir uno antes de confirmar. Se elige acá mismo: salir de la pantalla perdería el
  // enlace, que ya no está en la URL.
  if (estado.estado === "eligiendo" && negocios !== null) {
    return (
      <main className="tarjeta">
        {titulo}
        <p>Para confirmar el cambio, primero elegí un negocio.</p>
        <ListaDeNegocios
          negocios={negocios}
          alElegir={(id) => void elegir(id)}
        />
        {resultado?.tipo === "error" && <p role="alert">{resultado.mensaje}</p>}
        {destinoMfa !== null && (
          <>
            <p role="alert">
              Para entrar a ese negocio falta la verificación en dos pasos. Completala y después volvé a abrir el enlace
              del email. También podés elegir otro negocio.
            </p>
            <p>
              <Link className="ui-enlace-suelto" to={destinoMfa}>
                Ir a la verificación en dos pasos
              </Link>
            </p>
          </>
        )}
      </main>
    );
  }

  if (estado.estado !== "activa" || (estado.sesion.isOwner && estado.sesion.aal !== "aal2")) {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="alert">
          Para confirmar el cambio tenés que ingresar al panel con la cuenta que lo pidió. Después volvé a abrir el enlace
          del email.
        </p>
        <p>
          <Link to="/login" className="ui-enlace-suelto">Ingresar</Link>
        </p>
      </main>
    );
  }

  if (resultado?.tipo === "exito") {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="status">
          Listo, cambiaste tu email.{" "}
          {resultado.otrasSesionesCerradas
            ? "Cerramos tus otras sesiones: en tus otros dispositivos vas a tener que ingresar de nuevo. Esta sesión sigue abierta."
            : ""}
        </p>
        <p>
          <Link to="/cuenta" className="ui-enlace-suelto">Ir a Mi cuenta</Link>
        </p>
      </main>
    );
  }

  if (token === null) {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="alert">
          {resultado?.tipo === "error"
            ? resultado.mensaje
            : "El enlace para cambiar el email no es válido. Pedí el cambio de nuevo desde Mi cuenta."}
        </p>
        <p>
          <Link to="/cuenta" className="ui-enlace-suelto">Ir a Mi cuenta</Link>
        </p>
      </main>
    );
  }

  return (
    <main className="tarjeta">
      {titulo}
      {duda.hoja}
      <p>Confirmá que querés cambiar el email de tu cuenta por el que recibió este enlace.</p>
      {resultado?.tipo === "error" && <p role="alert">{resultado.mensaje}</p>}
      <div className="acciones">
        <button type="button" disabled={enviando} onClick={() => void confirmar()}>
          {enviando ? "Confirmando…" : "Confirmar cambio de email"}
        </button>
      </div>
    </main>
  );
}
