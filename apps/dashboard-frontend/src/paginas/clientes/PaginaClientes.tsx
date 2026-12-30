import { useCallback, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  detalleCliente,
  LIMITE_CLIENTES,
  listarClientes,
  type Cliente,
  type ResultadoAnonimizar,
} from "../../api/clientes";
import { cargarCamposExtra, type CampoExtra } from "../../compartido/camposExtra";
import { Estado } from "../../compartido/Estado";
import { formatearFechaHora } from "../../compartido/formato";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { AnonimizarCliente, AvisoAnonimizado } from "./AnonimizarCliente";
import { FormularioCliente } from "./FormularioCliente";
import { formatearTelefono, textoDeBusqueda } from "./telefono";
import { UnirCliente } from "./UnirCliente";
import "./clientes.css";

function etiquetaCanal(canal: string): string {
  if (canal === "telegram") return "Telegram";
  if (canal === "email") return "Email";
  if (canal === "whatsapp") return "WhatsApp";
  return "Otro canal";
}

function nombreVisible(c: Pick<Cliente, "sin_cliente_identificable" | "name">): string {
  return c.sin_cliente_identificable ? "Cliente anonimizado" : (c.name ?? "Sin nombre");
}

interface PropsDetalle {
  id: string;
  camposExtra: readonly CampoExtra[];
  puedeEditar: boolean;
  puedeAnonimizar: boolean;
  puedeUnir: boolean;
  alCambiar: () => void;
  alCerrar: () => void;
}

function DetalleCliente({
  id,
  camposExtra,
  puedeEditar,
  puedeAnonimizar,
  puedeUnir,
  alCambiar,
  alCerrar,
}: PropsDetalle) {
  const cargar = useCallback(() => detalleCliente(id), [id]);
  const { carga, recargar } = useCarga(cargar);
  const [editando, setEditando] = useState(false);
  const [anonimizado, setAnonimizado] = useState<ResultadoAnonimizar | null>(null);
  const [unido, setUnido] = useState(false);

  return (
    <div className="panel" role="region" aria-label="Detalle del cliente">
      <Estado carga={carga} reintentar={recargar}>
        {(c) => (
          <>
            <h2>{nombreVisible(c)}</h2>
            {c.sin_cliente_identificable ? (
              <p>
                Este cliente fue anonimizado
                {c.deleted_at ? ` el ${formatearFechaHora(c.deleted_at)}` : ""}: no quedan datos que lo identifiquen.
              </p>
            ) : (
              <>
                <dl>
                  <dt>Teléfono</dt>
                  <dd>{c.phone ? formatearTelefono(c.phone) : "-"}</dd>
                  <dt>Email</dt>
                  <dd>{c.email ?? "-"}</dd>
                  <dt>Canales</dt>
                  <dd>
                    {c.canales.length === 0 ? (
                      "-"
                    ) : (
                      <ul aria-label="Canales del cliente">
                        {c.canales.map((k, i) => (
                          <li key={`${k.canal}-${i}`}>
                            {etiquetaCanal(k.canal)} ({k.verificado ? "verificado" : "sin verificar"})
                          </li>
                        ))}
                      </ul>
                    )}
                  </dd>
                  {camposExtra.map((x) => (
                    <div key={x.key}>
                      <dt>{x.label}</dt>
                      <dd>{String(c.extra_data?.[x.key] ?? "-")}</dd>
                    </div>
                  ))}
                </dl>
                {editando ? (
                  <FormularioCliente
                    inicial={c}
                    camposExtra={camposExtra}
                    alGuardar={() => {
                      setEditando(false);
                      recargar();
                      alCambiar();
                    }}
                    alCancelar={() => setEditando(false)}
                    alVerExistente={() => setEditando(false)}
                  />
                ) : (
                  <div className="acciones">
                    {puedeEditar && (
                      <button type="button" onClick={() => setEditando(true)}>
                        Editar cliente
                      </button>
                    )}
                    {puedeUnir && (
                      <UnirCliente
                        cliente={c}
                        alUnir={() => {
                          setUnido(true);
                          recargar();
                          alCambiar();
                        }}
                      />
                    )}
                    {puedeAnonimizar && (
                      <AnonimizarCliente
                        cliente={c}
                        alAnonimizar={(r) => {
                          setAnonimizado(r);
                          recargar();
                          alCambiar();
                        }}
                      />
                    )}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </Estado>
      {unido && <p role="status">Las fichas se unieron. La otra ficha quedó anonimizada.</p>}
      {anonimizado && <AvisoAnonimizado resultado={anonimizado} />}
      <button type="button" onClick={alCerrar}>
        Cerrar detalle
      </button>
    </div>
  );
}

export function PaginaClientes() {
  const puedeEditar = usePermiso("manage_customers");
  const puedeAnonimizar = usePermiso("delete_customers");
  const puedeUnir = puedeEditar;
  const [consulta, setConsulta] = useSearchParams();
  const seleccionado = consulta.get("cliente");

  const [escrito, setEscrito] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [creando, setCreando] = useState(false);
  // Los campos accesorios los define cada local en sus ajustes; si no se pueden leer, no se ofrecen.
  const { carga: cargaExtras } = useCarga(cargarCamposExtra);
  const camposExtra = cargaExtras.estado === "lista" ? cargaExtras.datos : [];

  // `version` no se usa dentro: hace que `cargar` cambie y la lista se vuelva a pedir tras cada alta o edición.
  const cargar = useCallback(() => {
    void version;
    return listarClientes(busqueda, offset);
  }, [busqueda, offset, version]);
  const { carga, recargar } = useCarga(cargar);

  function buscar(e: FormEvent) {
    e.preventDefault();
    setOffset(0);
    setBusqueda(textoDeBusqueda(escrito));
  }

  function seleccionar(id: string | null) {
    setConsulta(id === null ? {} : { cliente: id }, { replace: true });
  }

  return (
    <section>
      <h1>Clientes</h1>
      {!puedeEditar && <p>Solo podés ver los clientes: modificarlos requiere un permiso que tu usuario no tiene.</p>}
      <form className="filtros" role="search" onSubmit={buscar}>
        <label>
          Buscar por nombre o teléfono
          <input value={escrito} maxLength={100} onChange={(e) => setEscrito(e.target.value)} />
        </label>
        <button type="submit">Buscar</button>
      </form>
      <Estado carga={carga} reintentar={recargar}>
        {({ clientes }) => (
          <>
            {clientes.length === 0 ? (
              <p>{busqueda === "" ? "Todavía no hay clientes." : "No se encontraron clientes con esa búsqueda."}</p>
            ) : (
              <ul className="clientes-lista" aria-label="Clientes">
                {clientes.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      className="clientes-fila"
                      aria-label={`Ver ${nombreVisible(c)}`}
                      aria-describedby={`cliente-telefono-${c.id}`}
                      aria-current={c.id === seleccionado}
                      onClick={() => seleccionar(c.id)}
                    >
                      <span className="clientes-datos">
                        <strong>{nombreVisible(c)}</strong>
                        <span id={`cliente-telefono-${c.id}`}>{c.phone ? formatearTelefono(c.phone) : "-"}</span>
                      </span>
                      <span aria-hidden="true">›</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {/* Con una sola página no hay a dónde moverse. */}
            {(offset > 0 || clientes.length >= LIMITE_CLIENTES) && (
              <div className="acciones">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - LIMITE_CLIENTES))}
                >
                  Anteriores
                </button>
                <button
                  type="button"
                  disabled={clientes.length < LIMITE_CLIENTES}
                  onClick={() => setOffset(offset + LIMITE_CLIENTES)}
                >
                  Siguientes
                </button>
              </div>
            )}
          </>
        )}
      </Estado>
      {puedeEditar && !creando && (
        <button type="button" onClick={() => setCreando(true)}>
          Nuevo cliente
        </button>
      )}
      {puedeEditar && creando && (
        <FormularioCliente
          inicial={null}
          camposExtra={camposExtra}
          alGuardar={() => {
            setCreando(false);
            setVersion((v) => v + 1);
          }}
          alCancelar={() => setCreando(false)}
          alVerExistente={() => setCreando(false)}
        />
      )}
      {seleccionado && (
        <DetalleCliente
          key={seleccionado}
          id={seleccionado}
          camposExtra={camposExtra}
          puedeEditar={puedeEditar}
          puedeAnonimizar={puedeAnonimizar}
          puedeUnir={puedeUnir}
          alCambiar={() => setVersion((v) => v + 1)}
          alCerrar={() => seleccionar(null)}
        />
      )}
    </section>
  );
}
