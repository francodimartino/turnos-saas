import { useNavigate } from "react-router-dom";
import { Boton } from "../ui/Boton";
import { Hoja } from "../ui/Hoja";
import type { BajaHecha } from "./datosDeBaja";
import { FALLO_CALENDARIO, LOS_RESUELVE_LA_AGENDA, turnos } from "./textos";
import { usePuedeResolver } from "./usePuedeResolver";
import "./bajas.css";

export const rutaDePasar = (profesionalId: string, turnoId?: string) =>
  `/profesionales/${encodeURIComponent(profesionalId)}/turnos${turnoId === undefined ? "" : `?turno=${encodeURIComponent(turnoId)}`}`;

interface Props {
  baja: BajaHecha;
  /** Por qué quedó inactivo en lugar de eliminarse. */
  explicacion?: string | undefined;
  /** "Más tarde" o "Cerrar": vuelve a la lista. */
  alCerrar: () => void;
}

/** La hoja "Listo. {nombre} ya no atiende.", con lo que queda por hacer. */
export function BajaTerminada({ baja, explicacion, alCerrar }: Props) {
  const navegar = useNavigate();
  const puedeResolver = usePuedeResolver();
  const quedan = baja.restantes ?? 0;
  return (
    <Hoja titulo={`Listo. ${baja.nombre} ya no atiende.`} textoCerrar={quedan > 0 ? "Más tarde" : "Cerrar"} alCerrar={alCerrar}>
      <div className="bajas-hoja">
        {explicacion !== undefined && <p>{explicacion}</p>}
        {baja.fallaCalendario && (
          <p className="bajas-aviso" role="alert">
            {FALLO_CALENDARIO}
          </p>
        )}
        {!puedeResolver && <p>{LOS_RESUELVE_LA_AGENDA}</p>}
        {quedan > 0 && (
          <>
            <p>
              <strong>{turnos(quedan)}</strong> {quedan === 1 ? "sigue" : "siguen"} a su nombre.
            </p>
            <Boton onClick={() => void navegar(rutaDePasar(baja.profesionalId))}>
              {quedan === 1 ? "Pasar el turno" : "Pasar los turnos"}
            </Boton>
          </>
        )}
      </div>
    </Hoja>
  );
}
