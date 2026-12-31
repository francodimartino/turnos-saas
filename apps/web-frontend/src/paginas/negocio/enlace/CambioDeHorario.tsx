import { useEffect, useMemo } from "react";
import { ErrorApi } from "../../../api/cliente";
import { horariosDelEnlace } from "../../../api/enlace";
import { SelectorDeHorarios } from "../../../compartido/horarios/SelectorDeHorarios";
import type { Horario } from "../../../compartido/horarios/tipos";
import { useHorarios } from "../../../compartido/horarios/useHorarios";
import { Boton } from "../../../compartido/ui/Boton";
import { descripcion } from "../../../compartido/turnos";

interface Props {
  slug: string;
  token: string;
  zona: string;
  elegido: Horario | null;
  ocupado: boolean;
  onElegir: (horario: Horario) => void;
  onGuardar: (inicio: string) => void;
  /** Pedir los horarios mostró que el enlace o el turno ya no admiten el cambio. */
  onFalloDelTurno: (error: ErrorApi) => void;
}

/** Códigos que no se arreglan reintentando la consulta de horarios: los resuelve la pantalla. */
const DEL_TURNO = ["enlace_no_disponible", "fuera_de_plazo", "turno_no_modificable", "cambio_ya_pendiente", "demasiados_cambios"];

/** Solo día y hora: el servicio y el profesional son los del turno. */
export function CambioDeHorario({ slug, token, zona, elegido, ocupado, onElegir, onGuardar, onFalloDelTurno }: Props) {
  const fuentes = useMemo(
    () => [{ id: "enlace", nombre: "los horarios del turno", consultar: (rango: { desde: string; hasta: string }, senal: AbortSignal) => horariosDelEnlace(slug, token, rango, senal) }],
    [slug, token],
  );
  const { estado, reintentar, verMas } = useHorarios({ fuentes, zonaHoraria: zona });

  const causa = estado.tipo === "error" && estado.causa instanceof ErrorApi && DEL_TURNO.includes(estado.causa.codigo) ? estado.causa : null;
  useEffect(() => {
    if (causa !== null) onFalloDelTurno(causa);
  }, [causa, onFalloDelTurno]);

  return (
    <>
      {causa === null && <SelectorDeHorarios estado={estado} zonaHoraria={zona} elegido={elegido?.inicio ?? null} onElegir={onElegir} onReintentar={reintentar} onVerMas={verMas} nivelDeTitulo={3} />}
      {elegido !== null && <p className="enlace-nota">Nuevo horario: {descripcion(elegido.inicio, zona)}.</p>}
      <p className="enlace-nota">Si el negocio tiene que aprobar el cambio, tu turno sigue en su horario original hasta que responda.</p>
      <Boton
        disabled={elegido === null || ocupado}
        onClick={() => {
          if (elegido !== null) onGuardar(elegido.inicio);
        }}
      >
        {ocupado ? "Guardando…" : "Guardar cambio"}
      </Boton>
    </>
  );
}
