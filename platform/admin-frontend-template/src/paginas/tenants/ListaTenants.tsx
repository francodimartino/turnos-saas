import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { esEstadoTenant, listarTenants, type EstadoTenant, type Tenant } from "../../api/panel";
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

/** Sin mayúsculas ni tildes: "peluqueria" encuentra "Peluquería". */
function normalizar(texto: string): string {
  return texto.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

function coincide(t: Tenant, buscado: string): boolean {
  return normalizar(t.name).includes(buscado) || normalizar(t.slug).includes(buscado);
}

function EnlaceAlta() {
  return (
    <Link to="/tenants/nuevo" className="ui-boton ui-boton-primario lista-negocios-alta">
      Dar de alta
    </Link>
  );
}

/* Los `role` explícitos mantienen la tabla como tabla aunque `lista.css` muestre cada fila como un bloque tocable. */
export function ListaTenants() {
  const [estado, setEstado] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const cargar = useCallback(() => listarTenants(estado || undefined), [estado]);
  const { carga, recargar } = useCarga(cargar);
  const buscado = normalizar(busqueda);
  const visibles = carga.tipo === "lista" ? carga.datos.filter((t) => coincide(t, buscado)) : [];

  return (
    <section className="lista-negocios">
      <div className="lista-negocios-cabecera">
        <h1>Negocios</h1>
        <EnlaceAlta />
      </div>
      <div className="lista-negocios-filtros">
        <input
          type="search"
          className="ui-control lista-negocios-buscador"
          aria-label="Buscar por nombre o dirección web"
          placeholder="Buscar por nombre o dirección web"
          value={busqueda}
          onChange={(e) => setBusqueda(e.target.value)}
        />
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
      </div>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />
      ) : carga.datos.length === 0 ? (
        estado === "" ? (
          <EstadoVacio titulo="Todavía no hay negocios." accion={<EnlaceAlta />} />
        ) : (
          <EstadoVacio titulo="No hay negocios para mostrar." />
        )
      ) : visibles.length === 0 ? (
        <EstadoVacio titulo={`No encontramos a «${busqueda.trim()}».`} />
      ) : (
        <table className="tabla-negocios" role="table">
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader">Nombre</th>
              <th role="columnheader">Dirección web</th>
              <th role="columnheader">Estado</th>
              <th role="columnheader">Dueño</th>
              <th role="columnheader">Pagado hasta</th>
              <th role="columnheader">Alta</th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {visibles.map((t) => (
              <tr key={t.id} role="row">
                <td role="cell" className="negocio-titulo">
                  <Link to={`/tenants/${t.id}`} className="ui-enlace-suelto negocio-nombre">
                    {t.name}
                  </Link>
                  {t.invitacion_pendiente && <Pastilla tono="alerta">Invitación pendiente</Pastilla>}
                </td>
                <td role="cell">
                  <span>agendemos.ar/{t.slug}</span>
                </td>
                <td role="cell">
                  <Pastilla tono={esEstadoTenant(t.status) ? TONOS[t.status] : "neutro"}>
                    {esEstadoTenant(t.status) ? ETIQUETAS_ESTADO[t.status] : t.status}
                  </Pastilla>
                </td>
                <td role="cell" data-columna="Dueño" className="negocio-dato">
                  <span>{t.owner_nombre ?? "Sin nombre"}</span>
                  {t.owner_email && <small>{t.owner_email}</small>}
                </td>
                <td role="cell" data-columna="Pagado hasta" className="negocio-dato">
                  <span>{fechaCalendario(t.paid_until)}</span>
                </td>
                <td role="cell" data-columna="Alta" className="negocio-dato">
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
