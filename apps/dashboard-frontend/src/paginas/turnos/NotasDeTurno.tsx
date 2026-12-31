import { useCallback, useEffect, useRef } from "react";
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
  alChocar?: (hayChoque: boolean) => void;
  /** El detalle también dice si el turno tiene un enlace privado en uso. */
  alSaberDelEnlace?: (enUso: boolean) => void;
}

/** Las notas de la persona del turno. Las trae el detalle del turno, no el listado. */
export function NotasDeTurno({ turnoId, clienteId, nombre, alFallarAfuera, alEditar, alChocar, alSaberDelEnlace }: Props) {
  const puedeEditar = usePermiso("manage_customers");
  const cargar = useCallback(() => detalleTurno(turnoId), [turnoId]);
  const { carga, recargar } = useCarga(cargar);
  // "Reintentar" desaparece cuando las notas llegan: el foco pasa a ellas.
  const reintentado = useRef(false);
  const caja = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (carga.estado !== "lista" || !reintentado.current) return;
    reintentado.current = false;
    caja.current?.querySelector<HTMLElement>("textarea, h3")?.focus();
  }, [carga]);

  const avisar = useRef(alSaberDelEnlace);
  useEffect(() => {
    avisar.current = alSaberDelEnlace;
  });
  useEffect(() => {
    if (carga.estado === "lista") avisar.current?.(carga.datos.enlace_en_uso === true);
  }, [carga]);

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
        <Boton
          variante="contorno"
          onClick={() => {
            reintentado.current = true;
            recargar();
          }}
        >
          Reintentar
        </Boton>
      </div>
    );
  }
  return (
    <div ref={caja}>
      <NotasInternas
      clienteId={clienteId}
      nombre={nombre}
      notas={carga.datos.notas}
      puedeEditar={puedeEditar}
      alFallarAfuera={alFallarAfuera}
      {...(alEditar ? { alEditar } : {})}
      {...(alChocar ? { alChocar } : {})}
      />
    </div>
  );
}
