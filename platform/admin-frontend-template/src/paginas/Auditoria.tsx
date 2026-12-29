import { useCallback, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { listarAudit, type FiltrosAudit } from "../api/panel";
import { ConCarga } from "../compartido/ConCarga";
import { ACCIONES, ENTIDADES, textoDetalle } from "../compartido/nombresAuditoria";
import { Tabla } from "../compartido/Tabla";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { EstadoVacio } from "../compartido/ui/Estados";
import { Select } from "../compartido/ui/Select";
import { useCarga } from "../compartido/useCarga";
import { fechaHora, localABuenosAires } from "../formato";
import { VerificarIntegridad } from "./VerificarIntegridad";

/** Nombres visibles de `actor_type`; un valor que el panel no conoce se muestra tal cual. */
const ACTORES: Readonly<Record<string, string>> = {
  platform_admin: "Administrador de la plataforma",
  staff: "Personal del negocio",
  bot: "Bot",
  web: "Web de reservas",
  system: "Sistema",
};

const ACCIONES_ORDENADAS = Object.entries(ACCIONES).sort(([, a], [, b]) => a.localeCompare(b, "es"));

/** Visor de `audit_log` de un tenant. Las fechas de los filtros son hora de Buenos Aires. */
export function Auditoria() {
  const { id = "" } = useParams();
  const [accion, setAccion] = useState("");
  const [actor, setActor] = useState("");
  const [desde, setDesde] = useState("");
  const [hasta, setHasta] = useState("");
  const [filtros, setFiltros] = useState<FiltrosAudit>({});
  const cargar = useCallback(() => listarAudit(id, filtros), [id, filtros]);
  const { carga } = useCarga(cargar);

  function filtrar(e: FormEvent) {
    e.preventDefault();
    setFiltros({
      action: accion || undefined,
      actor_type: actor || undefined,
      desde: localABuenosAires(desde),
      hasta: localABuenosAires(hasta),
    });
  }

  return (
    <section>
      <p>
        <Link className="volver" to={`/tenants/${id}`}>← Ficha del negocio</Link>
      </p>
      <h1>Auditoría</h1>
      <VerificarIntegridad tenantId={id} />
      <VerificarIntegridad />
      <form className="fila filtros" onSubmit={filtrar}>
        <Select etiqueta="Acción" value={accion} onChange={(e) => setAccion(e.target.value)}>
          <option value="">Todas</option>
          {ACCIONES_ORDENADAS.map(([codigo, nombre]) => (
            <option key={codigo} value={codigo}>
              {nombre}
            </option>
          ))}
        </Select>
        <Select etiqueta="Actor" value={actor} onChange={(e) => setActor(e.target.value)}>
          <option value="">Todos</option>
          <option value="platform_admin">{ACTORES["platform_admin"]}</option>
          <option value="staff">{ACTORES["staff"]}</option>
          <option value="bot">{ACTORES["bot"]}</option>
          <option value="web">{ACTORES["web"]}</option>
          <option value="system">{ACTORES["system"]}</option>
        </Select>
        <Campo etiqueta="Desde (hora de Buenos Aires)" type="datetime-local" value={desde} onChange={(e) => setDesde(e.target.value)} />
        <Campo etiqueta="Hasta (hora de Buenos Aires)" type="datetime-local" value={hasta} onChange={(e) => setHasta(e.target.value)} />
        <Boton type="submit">Filtrar</Boton>
      </form>
      <ConCarga
        carga={carga}
        hijos={(entradas) =>
          entradas.length === 0 ? (
            <EstadoVacio titulo="No hay registros para esos filtros." />
          ) : (
            <Tabla
              columnas={["Fecha (Buenos Aires)", "Acción", "Actor", "Entidad", "Detalle"]}
              filas={entradas.map((en) => ({
                id: String(en.id),
                celdas: [
                  fechaHora(en.created_at),
                  ACCIONES[en.action] ?? en.action,
                  ACTORES[en.actor_type] ?? en.actor_type,
                  en.entity === null ? "—" : (ENTIDADES[en.entity] ?? en.entity),
                  en.metadata ? textoDetalle(en.metadata) : "—",
                ],
              }))}
            />
          )
        }
      />
    </section>
  );
}
