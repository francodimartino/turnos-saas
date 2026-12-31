import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { DemasiadosPedidos } from "../auth/DemasiadosPedidos";
import { SinConexion } from "../auth/SinConexion";
import { useSesion } from "../auth/SesionContext";
import { SinAcceso } from "../auth/SinAcceso";
import { esRutaInterna } from "../auth/useContinuarTrasLogin";
import { CargandoEntrada, Entrada } from "../compartido/Entrada";
import { mensajeDeError } from "../compartido/errores";
import { InvitacionesPendientes } from "../compartido/InvitacionesPendientes";
import { ListaDeNegocios } from "../compartido/ListaDeNegocios";
import { Boton } from "../compartido/ui/Boton";

/** Con varios negocios, se elige en cada ingreso con cuál trabajar. */
export function ElegirNegocio() {
  const { estado, negocios, pasoMfa, entrar, recargar, salir } = useSesion();
  const navegar = useNavigate();
  const { desde, aviso } = (useLocation().state ?? {}) as { desde?: string; aviso?: string };
  const [error, setError] = useState<string | null>(aviso ?? null);
  const [entrando, setEntrando] = useState(false);

  if (estado.estado === "cargando") return <CargandoEntrada />;
  if (estado.estado === "limitada") return <DemasiadosPedidos limite={estado} />;
  if (estado.estado === "sin_conexion") return <SinConexion />;
  if (estado.estado === "anonima") {
    const destinoMfa = pasoMfa ? `/mfa/${pasoMfa.paso}` : null;
    return <Navigate to={destinoMfa ?? "/login"} replace />;
  }
  if (estado.estado === "sin_acceso") return <SinAcceso />;
  // Con un aviso que mostrar, la pantalla se queda aunque haya un solo negocio.
  if (negocios !== null && negocios.length <= 1 && aviso === undefined) return <Navigate to="/" replace />;

  async function elegir(id: string) {
    setError(null);
    setEntrando(true);
    const destino = esRutaInterna(desde) && desde !== "/elegir-negocio" ? desde : "/";
    try {
      const resultado = await entrar(id, () => navegar(destino, { replace: true }));
      if (resultado !== "ok") navegar(resultado);
    } catch (e) {
      setError(mensajeDeError(e));
    } finally {
      setEntrando(false);
    }
  }

  return (
    <Entrada titulo="¿A cuál entrás?" proposito="Elegí un negocio">
      {negocios === null ? (
        <>
          <p role="alert">Algo se trabó. No pudimos cargar tus negocios.</p>
          <Boton onClick={() => void recargar()}>Reintentar</Boton>
        </>
      ) : (
        <ListaDeNegocios conRol negocios={negocios} deshabilitada={entrando} alElegir={(id) => void elegir(id)} />
      )}
      {error && <p role="alert">{error}</p>}
      <InvitacionesPendientes />
      <p className="entrada-pie">
        <button type="button" className="entrada-enlace ui-enlace-suelto" onClick={() => void salir()}>
          Cerrar sesión
        </button>
      </p>
    </Entrada>
  );
}
