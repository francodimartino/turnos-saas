import { useCallback, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { listarAudit, type FiltrosAudit } from "../api/panel";
import { ConCarga } from "../compartido/ConCarga";
import { ACCIONES, ENTIDADES, textoDetalle } from "../compartido/nombresAuditoria";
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
        <Link to={`/tenants/${id}`} className="ui-enlace-suelto">← Ficha del negocio</Link>
      </p>
      <h1>Auditoría</h1>
      <VerificarIntegridad tenantId={id} />
      <VerificarIntegridad />
      <form className="fila filtros" onSubmit={filtrar}>
        <label>
          Acción
          <select value={accion} onChange={(e) => setAccion(e.target.value)}>
            <option value="">Todas</option>
            {ACCIONES_ORDENADAS.map(([codigo, nombre]) => (
              <option key={codigo} value={codigo}>
                {nombre}
              </option>
            ))}
          </select>
        </label>
        <label>
          Actor
          <select value={actor} onChange={(e) => setActor(e.target.value)}>
            <option value="">Todos</option>
            <option value="platform_admin">{ACTORES["platform_admin"]}</option>
            <option value="staff">{ACTORES["staff"]}</option>
            <option value="bot">{ACTORES["bot"]}</option>
            <option value="web">{ACTORES["web"]}</option>
            <option value="system">{ACTORES["system"]}</option>
          </select>
        </label>
        <label>
          Desde (hora de Buenos Aires)
          <input type="datetime-local" value={desde} onChange={(e) => setDesde(e.target.value)} />
        </label>
        <label>
          Hasta (hora de Buenos Aires)
          <input type="datetime-local" value={hasta} onChange={(e) => setHasta(e.target.value)} />
        </label>
        <button type="submit">Filtrar</button>
      </form>
      <ConCarga
        carga={carga}
        hijos={(entradas) =>
          entradas.length === 0 ? (
            <p>No hay registros para esos filtros.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Fecha (Buenos Aires)</th>
                  <th>Acción</th>
                  <th>Actor</th>
                  <th>Entidad</th>
                  <th>Detalle</th>
                </tr>
              </thead>
              <tbody>
                {entradas.map((en) => (
                  <tr key={en.id}>
                    <td>{fechaHora(en.created_at)}</td>
                    <td>{ACCIONES[en.action] ?? en.action}</td>
                    <td>{ACTORES[en.actor_type] ?? en.actor_type}</td>
                    <td>{en.entity === null ? "—" : (ENTIDADES[en.entity] ?? en.entity)}</td>
                    <td>
                      {en.metadata ? textoDetalle(en.metadata) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        }
      />
    </section>
  );
}
