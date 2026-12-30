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
import { formatearFechaHora } from "../../compartido/formato";
import { Boton } from "../../compartido/ui/Boton";
import { clases } from "../../compartido/ui/clases";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { AnonimizarCliente, AvisoAnonimizado } from "./AnonimizarCliente";
import { FormularioCliente } from "./FormularioCliente";
import { Avatar, EstadoDeCarga, useFocoAlAbrir } from "./Piezas";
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
  const foco = useFocoAlAbrir();

  return (
    <div className="clientes-ficha" role="region" aria-label="Detalle del cliente" ref={foco} tabIndex={-1}>
      <EstadoDeCarga carga={carga} reintentar={recargar}>
        {(c) => (
          <>
            <div className="clientes-identidad">
              <Avatar nombre={c.sin_cliente_identificable ? null : c.name} />
              <h2>{nombreVisible(c)}</h2>
            </div>
            {c.sin_cliente_identificable ? (
              <p>
                Este cliente fue anonimizado
                {c.deleted_at ? ` el ${formatearFechaHora(c.deleted_at)}` : ""}: no quedan datos que lo identifiquen.
              </p>
            ) : (
              <>
                <dl className="clientes-datos">
                  <div>
                    <dt>Teléfono</dt>
                    <dd>{c.phone ?? "-"}</dd>
                  </div>
                  <div>
                    <dt>Email</dt>
                    <dd>{c.email ?? "-"}</dd>
                  </div>
                  <div>
                    <dt>Canales</dt>
                    <dd>
                      {c.canales.length === 0 ? (
                        "-"
                      ) : (
                        <ul className="clientes-canales" aria-label="Canales del cliente">
                          {c.canales.map((k, i) => (
                            <li key={`${k.canal}-${i}`}>
                              <Pastilla tono={k.verificado ? "exito" : "neutro"}>
                                {etiquetaCanal(k.canal)} ({k.verificado ? "verificado" : "sin verificar"})
                              </Pastilla>
                            </li>
                          ))}
                        </ul>
                      )}
                    </dd>
                  </div>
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
                  <div className="clientes-acciones">
                    {puedeEditar && <Boton onClick={() => setEditando(true)}>Editar cliente</Boton>}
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
      </EstadoDeCarga>
      {unido && (
        <p className="clientes-exito" role="status">
          Las fichas se unieron. La otra ficha quedó anonimizada.
        </p>
      )}
      {anonimizado && <AvisoAnonimizado resultado={anonimizado} />}
      <Boton variante="secundario" className="clientes-cerrar" onClick={alCerrar}>
        Cerrar detalle
      </Boton>
    </div>
  );
}

interface PropsAlta {
  camposExtra: readonly CampoExtra[];
  alGuardar: () => void;
  alCerrar: () => void;
}

function AltaDeCliente({ camposExtra, alGuardar, alCerrar }: PropsAlta) {
  const foco = useFocoAlAbrir();
  return (
    <div className="clientes-alta" ref={foco} tabIndex={-1}>
      <h2>Nuevo cliente</h2>
      <FormularioCliente
        inicial={null}
        camposExtra={camposExtra}
        alGuardar={alGuardar}
        alCancelar={alCerrar}
        alVerExistente={alCerrar}
      />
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
    setBusqueda(escrito);
  }

  function seleccionar(id: string | null) {
    setConsulta(id === null ? {} : { cliente: id }, { replace: true });
  }

  const hayFormulario = puedeEditar && creando;
  const hayLateral = hayFormulario || Boolean(seleccionado);

  return (
    <section className="clientes">
      <header className="clientes-cabecera">
        <h1>Clientes</h1>
        {puedeEditar && !creando && <Boton onClick={() => setCreando(true)}>Nuevo cliente</Boton>}
      </header>
      {!puedeEditar && (
        <p className="clientes-nota">
          Solo podés ver los clientes: modificarlos requiere un permiso que tu usuario no tiene.
        </p>
      )}
      <form className="clientes-buscador" role="search" onSubmit={buscar}>
        <label>
          Buscar por nombre o teléfono
          <input className="ui-control" value={escrito} maxLength={100} onChange={(e) => setEscrito(e.target.value)} />
        </label>
        <Boton variante="secundario" type="submit">
          Buscar
        </Boton>
      </form>
      <div className={clases("clientes-cuerpo", hayLateral && "clientes-cuerpo-con-lateral")}>
        {/* Antes que la lista: en pantallas angostas lo recién abierto queda arriba, en el mismo orden del foco. */}
        {hayLateral && (
          <div className="clientes-lateral">
            {hayFormulario && (
              <AltaDeCliente
                camposExtra={camposExtra}
                alGuardar={() => {
                  setCreando(false);
                  setVersion((v) => v + 1);
                }}
                alCerrar={() => setCreando(false)}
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
          </div>
        )}
        <div className="clientes-lista">
          <EstadoDeCarga carga={carga} reintentar={recargar}>
            {({ clientes }) => (
              <>
                {clientes.length === 0 ? (
                  <EstadoVacio
                    titulo={
                      busqueda === "" ? "Todavía no hay clientes." : "No se encontraron clientes con esa búsqueda."
                    }
                  />
                ) : (
                  // Los roles van a la vista: en el celular las filas se dibujan como tarjetas y la tabla no se pierde.
                  <table className="clientes-tabla" role="table">
                    <thead role="rowgroup">
                      <tr role="row">
                        <th role="columnheader">Nombre</th>
                        <th role="columnheader">Teléfono</th>
                        <th role="columnheader">Acciones</th>
                      </tr>
                    </thead>
                    <tbody role="rowgroup">
                      {clientes.map((c) => (
                        <tr key={c.id} role="row" aria-current={c.id === seleccionado ? "true" : undefined}>
                          <td role="cell">
                            <span className="clientes-identidad">
                              <Avatar nombre={c.sin_cliente_identificable ? null : c.name} />
                              <span>{nombreVisible(c)}</span>
                            </span>
                          </td>
                          <td role="cell">{c.phone ?? "-"}</td>
                          <td role="cell">
                            <Boton variante="secundario" onClick={() => seleccionar(c.id)}>
                              Ver {nombreVisible(c)}
                            </Boton>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <div className="clientes-paginas">
                  <Boton
                    variante="secundario"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - LIMITE_CLIENTES))}
                  >
                    Anteriores
                  </Boton>
                  <Boton
                    variante="secundario"
                    disabled={clientes.length < LIMITE_CLIENTES}
                    onClick={() => setOffset(offset + LIMITE_CLIENTES)}
                  >
                    Siguientes
                  </Boton>
                </div>
              </>
            )}
          </EstadoDeCarga>
        </div>
      </div>
    </section>
  );
}
