import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { SinAcceso } from "../auth/SinAcceso";
import { esRutaInterna } from "../auth/useContinuarTrasLogin";
import { mensajeDeError } from "../compartido/errores";
import { ListaDeNegocios } from "../compartido/ListaDeNegocios";

/** Con varios negocios, se elige en cada ingreso con cuál trabajar. */
export function ElegirNegocio() {
  const { estado, negocios, pasoMfa, entrar, recargar, salir } = useSesion();
  const navegar = useNavigate();
  const { desde, aviso } = (useLocation().state ?? {}) as { desde?: string; aviso?: string };
  const [error, setError] = useState<string | null>(aviso ?? null);
  const [entrando, setEntrando] = useState(false);

  if (estado.estado === "cargando") return <p role="status">Cargando…</p>;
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
    <main className="tarjeta">
      <h1>Elegí un negocio</h1>
      {negocios === null ? (
        <>
          <p role="alert">No pudimos cargar tus negocios.</p>
          <button type="button" onClick={() => void recargar()}>
            Probar de nuevo
          </button>
        </>
      ) : (
        <ListaDeNegocios negocios={negocios} deshabilitada={entrando} alElegir={(id) => void elegir(id)} />
      )}
      {error && <p role="alert">{error}</p>}
      <p>
        <button type="button" onClick={() => void salir()}>
          Cerrar sesión
        </button>
      </p>
    </main>
  );
}
