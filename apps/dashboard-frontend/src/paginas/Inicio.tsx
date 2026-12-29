import { useSesion } from "../auth/SesionContext";
import { usePermiso } from "../compartido/usePermiso";
import { ResumenDelDia } from "./resumen/ResumenDelDia";
import "./resumen/resumen.css";

export function Inicio() {
  const { estado } = useSesion();
  const puedeVer = usePermiso("view_bookings");
  const puedeAprobar = usePermiso("approve_bookings");
  if (estado.estado !== "activa") return null;
  return (
    <section className="inicio">
      {puedeVer ? (
        <ResumenDelDia puedeAprobar={puedeAprobar} />
      ) : (
        <>
          <h1>Panel</h1>
          <p>Tu usuario no tiene permiso para ver los turnos. Usá el menú para ir a las demás secciones.</p>
        </>
      )}
    </section>
  );
}
