import { useCallback } from "react";
import { detalleTurno } from "../../api/agenda";
import { NotasInternas } from "../../compartido/NotasInternas";
import { TrasUnMomento } from "../../compartido/TrasUnMomento";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";

interface Props {
  turnoId: string;
  clienteId: string;
  nombre: string;
  alFallarAfuera: (mensaje: string) => void;
  alEditar?: () => void;
}

/** Las notas de la persona del turno. Las trae el detalle del turno, no el listado. */
export function NotasDeTurno({ turnoId, clienteId, nombre, alFallarAfuera, alEditar }: Props) {
  const puedeEditar = usePermiso("manage_customers");
  const cargar = useCallback(() => detalleTurno(turnoId), [turnoId]);
  const { carga, recargar } = useCarga(cargar);

  if (carga.estado === "cargando") {
    return (
      <TrasUnMomento>
        <p className="turno-meta">Cargando las notas…</p>
      </TrasUnMomento>
    );
  }
  if (carga.estado === "error") {
    return (
      <div className="notas-fallo">
        <p role="alert">No pudimos cargar las notas.</p>
        <Boton variante="contorno" onClick={recargar}>
          Reintentar
        </Boton>
      </div>
    );
  }
  return (
    <NotasInternas
      clienteId={clienteId}
      nombre={nombre}
      notas={carga.datos.notas}
      puedeEditar={puedeEditar}
      alFallarAfuera={alFallarAfuera}
      {...(alEditar ? { alEditar } : {})}
    />
  );
}
