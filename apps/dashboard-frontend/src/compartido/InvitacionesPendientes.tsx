import { Link } from "react-router-dom";
import { listarInvitaciones } from "../api/auth";
import { EstadoError } from "./ui/Estados";
import { useCarga } from "./useCarga";

/** Las invitaciones que la cuenta de la sesión todavía no aceptó. Cada una se acepta en la pantalla de siempre
 * (`/invitaciones/{id}`). Sin ninguna dibuja `sinNinguna`; si no se pueden pedir lo dice y ofrece reintentar, porque no
 * es lo mismo que no tener ninguna. */
export function InvitacionesPendientes({ sinNinguna = null }: { sinNinguna?: React.ReactNode }) {
  const { carga, recargar } = useCarga(listarInvitaciones);

  if (carga.estado === "cargando") return null;
  if (carga.estado === "lista" && carga.datos.length === 0) return <>{sinNinguna}</>;
  return (
    <>
      <h2>Invitaciones pendientes</h2>
      {carga.estado === "error" ? (
        <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />
      ) : (
        <ul>
          {carga.datos.map((i) => (
            <li key={i.id}>
              <Link className="ui-enlace-suelto" to={`/invitaciones/${encodeURIComponent(i.id)}`}>
                {i.nombre}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
