import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { listarInvitaciones, type Invitacion } from "../api/auth";

/** Las invitaciones que la cuenta de la sesión todavía no aceptó. Sin ninguna (o si no se pueden pedir) no dibuja nada
 * salvo `sinNinguna`. Cada una se acepta en la pantalla de siempre (`/invitaciones/{id}`). */
export function InvitacionesPendientes({ sinNinguna = null }: { sinNinguna?: React.ReactNode }) {
  const [invitaciones, setInvitaciones] = useState<Invitacion[] | null>(null);

  useEffect(() => {
    let vigente = true;
    listarInvitaciones().then(
      (lista) => vigente && setInvitaciones(lista),
      () => vigente && setInvitaciones([]),
    );
    return () => {
      vigente = false;
    };
  }, []);

  if (invitaciones === null) return null;
  if (invitaciones.length === 0) return <>{sinNinguna}</>;
  return (
    <>
      <h2>Invitaciones pendientes</h2>
      <ul>
        {invitaciones.map((i) => (
          <li key={i.id}>
            <Link className="ui-enlace-suelto" to={`/invitaciones/${encodeURIComponent(i.id)}`}>
              {i.nombre}
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
