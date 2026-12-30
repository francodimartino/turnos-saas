import { useState } from "react";
import { listarProfesionales } from "../../api/catalogo";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Select } from "../../compartido/ui/Select";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { Bloqueos } from "./Bloqueos";
import { ReglasSemanales } from "./ReglasSemanales";

export function PaginaDisponibilidad() {
  const puedeEditar = usePermiso("manage_schedule");
  const { carga, recargar } = useCarga(listarProfesionales);
  const [elegido, setElegido] = useState<string | null>(null);

  return (
    <section className="gestion">
      <h1>Disponibilidad</h1>
      {!puedeEditar && (
        <p className="gestion-nota">Solo podés ver la disponibilidad: modificarla requiere un permiso que tu usuario no tiene.</p>
      )}
      <EstadoDeCarga carga={carga} reintentar={recargar}>
        {(profesionales) => {
          const profesionalId = elegido ?? profesionales[0]?.id ?? null;
          return (
            <div className="gestion-bloques">
              {profesionalId !== null && (
                <div className="gestion-selector">
                  <Select etiqueta="Profesional" value={profesionalId} onChange={(e) => setElegido(e.target.value)}>
                    {profesionales.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.is_active ? "" : " (inactivo)"}
                      </option>
                    ))}
                  </Select>
                </div>
              )}
              <div className="gestion-columnas">
                {profesionalId === null ? (
                  <EstadoVacio titulo="Primero cargá un profesional en la sección Profesionales." />
                ) : (
                  <ReglasSemanales key={profesionalId} profesionalId={profesionalId} puedeEditar={puedeEditar} />
                )}
                <Bloqueos profesionales={profesionales} puedeEditar={puedeEditar} />
              </div>
            </div>
          );
        }}
      </EstadoDeCarga>
    </section>
  );
}
