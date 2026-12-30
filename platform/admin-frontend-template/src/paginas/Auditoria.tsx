import { useCallback, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { listarAudit, obtenerTenant, type EntradaAudit, type FiltrosAudit } from "../api/panel";
import { Boton } from "../compartido/ui/Boton";
import { EstadoCargando, EstadoError, EstadoVacio } from "../compartido/ui/Estados";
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
  const { carga, recargar } = useCarga(cargar);
  const cargarTenant = useCallback(() => obtenerTenant(id), [id]);
  const negocio = useCarga(cargarTenant).carga;
  const filtrado = Object.values(filtros).some(Boolean);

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
    <section className="pantalla">
      <p className="volver">
        <Link to={`/tenants/${id}`} className="ui-enlace-suelto">
          ‹ {negocio.tipo === "lista" ? negocio.datos.name : "Ficha del negocio"}
        </Link>
      </p>
      <h1>Auditoría</h1>
      <VerificarIntegridad tenantId={id} />
      <VerificarIntegridad />
      <form className="fila filtros ui-tarjeta" onSubmit={filtrar}>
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
        <Boton type="submit" variante="secundario">
          Filtrar
        </Boton>
      </form>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje="No pudimos cargar la auditoría." alReintentar={recargar} />
      ) : carga.datos.length === 0 ? (
        <EstadoVacio titulo={filtrado ? "No hay registros para esos filtros." : "Todavía no hay nada registrado."} />
      ) : (
        <ul className="filas filas-tarjeta" aria-label="Registro">
          {carga.datos.map((en) => (
            <Registro key={en.id} en={en} />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Una fila del registro: la acción, quién y cuándo (con el motivo si fue una consulta) y el detalle. */
function Registro({ en }: { en: EntradaAudit }) {
  const metadata = { ...en.metadata };
  const motivo = en.action === "impersonate_view" && typeof metadata.motivo === "string" ? metadata.motivo : null;
  if (motivo !== null) delete metadata.motivo;
  const detalle = [
    en.entity === null ? null : (ENTIDADES[en.entity] ?? en.entity),
    Object.keys(metadata).length > 0 ? textoDetalle(metadata) : null,
  ].filter(Boolean);
  return (
    <li className="fila-dato">
      <div>
        <span className="fila-titulo">{ACCIONES[en.action] ?? en.action}</span>
        <span className="fila-detalle">
          {ACTORES[en.actor_type] ?? en.actor_type} · {fechaHora(en.created_at)}
          {motivo !== null && ` · Motivo: ${motivo}`}
        </span>
        {detalle.length > 0 && <span className="fila-detalle">{detalle.join(" · ")}</span>}
      </div>
    </li>
  );
}
