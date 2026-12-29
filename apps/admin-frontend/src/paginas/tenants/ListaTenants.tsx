import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { esEstadoTenant, listarTenants, type EstadoTenant } from "../../api/panel";
import { ETIQUETAS_ESTADO } from "../../compartido/EstadoTenant";
import { EstadoCargando, EstadoError, EstadoVacio } from "../../compartido/ui/Estados";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { Select } from "../../compartido/ui/Select";
import { useCarga } from "../../compartido/useCarga";
import { fechaCalendario, fechaHora } from "../../formato";
import "./lista.css";

const TONOS: Record<EstadoTenant, "exito" | "alerta" | "error" | "neutro"> = {
  active: "exito",
  suspended: "alerta",
  inactive: "error",
  purging: "alerta",
  purged: "neutro",
};

/* Los `role` explícitos mantienen la tabla como tabla cuando `lista.css` la muestra en tarjetas. */
export function ListaTenants() {
  const [estado, setEstado] = useState("");
  const cargar = useCallback(() => listarTenants(estado || undefined), [estado]);
  const { carga, recargar } = useCarga(cargar);

  return (
    <section className="lista-negocios">
      <h1>Negocios</h1>
      <div className="lista-negocios-cabecera">
        <div className="lista-negocios-filtro">
          <Select etiqueta="Estado" value={estado} onChange={(e) => setEstado(e.target.value)}>
            <option value="">Todos</option>
            {Object.entries(ETIQUETAS_ESTADO).map(([valor, etiqueta]) => (
              <option key={valor} value={valor}>
                {etiqueta}
              </option>
            ))}
          </Select>
        </div>
        <Link to="/tenants/nuevo" className="ui-boton ui-boton-primario lista-negocios-alta">
          Nuevo negocio
        </Link>
      </div>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />
      ) : carga.datos.length === 0 ? (
        <EstadoVacio titulo="No hay negocios para mostrar." />
      ) : (
        <table className="tabla-negocios" role="table">
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader">Nombre</th>
              <th role="columnheader">Dirección web</th>
              <th role="columnheader">Dueño</th>
              <th role="columnheader">Estado</th>
              <th role="columnheader">Pagado hasta</th>
              <th role="columnheader">Alta</th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {carga.datos.map((t) => (
              <tr key={t.id} role="row">
                <td role="cell">
                  <Link to={`/tenants/${t.id}`} className="negocio-nombre">
                    {t.name}
                  </Link>
                  {t.invitacion_pendiente && <Pastilla tono="alerta">Invitación pendiente</Pastilla>}
                </td>
                <td role="cell" data-columna="Dirección web">
                  <span>{t.slug}</span>
                </td>
                <td role="cell" data-columna="Dueño">
                  <span className="negocio-dueno">
                    {t.owner_nombre ?? "Sin nombre"}
                    {t.owner_email && <small>{t.owner_email}</small>}
                  </span>
                </td>
                <td role="cell" data-columna="Estado" className="negocio-estado">
                  <Pastilla tono={esEstadoTenant(t.status) ? TONOS[t.status] : "neutro"}>
                    {esEstadoTenant(t.status) ? ETIQUETAS_ESTADO[t.status] : t.status}
                  </Pastilla>
                </td>
                <td role="cell" data-columna="Pagado hasta">
                  <span>{fechaCalendario(t.paid_until)}</span>
                </td>
                <td role="cell" data-columna="Alta">
                  <span>{fechaHora(t.created_at)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
