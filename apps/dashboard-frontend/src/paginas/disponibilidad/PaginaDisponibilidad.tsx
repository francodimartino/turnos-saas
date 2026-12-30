import { useState } from "react";
import { listarProfesionales, type Profesional } from "../../api/catalogo";
import { pedirSalida } from "../../compartido/salidas";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Chip } from "../../compartido/ui/Pastilla";
import { usePermiso } from "../../compartido/usePermiso";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import "../../compartido/ajustes.css";
import { Bloqueos } from "./Bloqueos";
import { Cargado } from "./estados";
import { ReglasSemanales } from "./ReglasSemanales";
import "./disponibilidad.css";

const PESTANAS = ["Horarios", "Bloqueos"] as const;

function Contenido({ profesionales, puedeEditar }: { profesionales: Profesional[]; puedeEditar: boolean }) {
  const [pestana, setPestana] = useState<(typeof PESTANAS)[number]>("Horarios");
  const [elegido, setElegido] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const profesionalId = elegido ?? profesionales[0]?.id ?? null;

  const cabecera = (
    <>
      <Cabecera puedeEditar={puedeEditar} />
      <div className="disp-chips" role="group" aria-label="Qué ver">
        {PESTANAS.map((p) => (
          <Chip
            key={p}
            seleccionado={pestana === p}
            disabled={ocupado}
            onClick={() => {
              if (p !== pestana) pedirSalida(() => setPestana(p));
            }}
          >
            {p}
          </Chip>
        ))}
      </div>
    </>
  );

  if (pestana === "Bloqueos") return <Bloqueos profesionales={profesionales} puedeEditar={puedeEditar} cabecera={cabecera} />;

  return (
    <>
      {cabecera}
      {profesionalId === null ? (
        <EstadoVacio titulo="Primero cargá un profesional en la sección Profesionales." />
      ) : (
        <>
          <div className="disp-chips" role="group" aria-label="Profesional">
            {profesionales.map((p) => (
              <Chip
                key={p.id}
                seleccionado={p.id === profesionalId}
                disabled={ocupado}
                onClick={() => {
                  if (p.id !== profesionalId) pedirSalida(() => setElegido(p.id));
                }}
              >
                {p.name}
                {p.is_active ? "" : " (inactivo)"}
              </Chip>
            ))}
          </div>
          <ReglasSemanales key={profesionalId} profesionalId={profesionalId} puedeEditar={puedeEditar} alOcupar={setOcupado} />
        </>
      )}
    </>
  );
}

function Cabecera({ puedeEditar }: { puedeEditar: boolean }) {
  return (
    <>
      <VolverAHoy />
      <h1>Disponibilidad</h1>
      {!puedeEditar && <p>Solo podés ver la disponibilidad: modificarla requiere un permiso que tu usuario no tiene.</p>}
    </>
  );
}

export function PaginaDisponibilidad() {
  const puedeEditar = usePermiso("manage_schedule");
  return (
    <section className="ajustes disponibilidad">
      <Cargado cargar={listarProfesionales} que="los profesionales" antes={<Cabecera puedeEditar={puedeEditar} />}>
        {(profesionales) => <Contenido profesionales={profesionales} puedeEditar={puedeEditar} />}
      </Cargado>
    </section>
  );
}
