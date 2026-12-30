import { Navigate, Outlet, useLocation } from "react-router-dom";
import { CargandoEntrada } from "../compartido/Entrada";
import { DemasiadosPedidos } from "./DemasiadosPedidos";
import { SinConexion } from "./SinConexion";
import { useSesion } from "./SesionContext";
import { SinAcceso } from "./SinAcceso";

/**
 * Guarda de rutas privadas.
 *  - 429 al cargar la sesión: se avisa y se deja reintentar, sin salir de la ruta.
 *  - Sin sesión: a /login (o al paso de MFA pendiente, si el login ya dijo cuál es).
 *  - Varios negocios y ninguno elegido: a /elegir-negocio. Ninguno: sin acceso.
 *  - Owner con `aal1`: nunca ve el panel; se lo manda al enrollment/verificación de MFA (§3.6).
 * El backend es el que decide de verdad (rechaza `aal1` de owners); esto es la experiencia de usuario.
 */
export function RutaProtegida() {
  const { estado, pasoMfa } = useSesion();
  const ubicacion = useLocation();

  if (estado.estado === "cargando") return <CargandoEntrada />;
  if (estado.estado === "limitada") return <DemasiadosPedidos limite={estado} />;
  if (estado.estado === "sin_conexion") return <SinConexion />;

  const destinoMfa = pasoMfa ? (pasoMfa.paso === "enrolar" ? "/mfa/enrolar" : "/mfa/verificar") : null;

  if (estado.estado === "sin_acceso") return <SinAcceso />;
  if (estado.estado === "eligiendo") {
    return <Navigate to="/elegir-negocio" replace state={{ desde: ubicacion.pathname }} />;
  }
  if (estado.estado === "anonima") {
    if (destinoMfa) return <Navigate to={destinoMfa} replace />;
    return <Navigate to="/login" replace state={{ desde: ubicacion.pathname }} />;
  }
  if (estado.sesion.isOwner && estado.sesion.aal !== "aal2") {
    return <Navigate to={destinoMfa ?? "/login"} replace />;
  }
  return <Outlet />;
}
