import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { LIMITE_CLIENTES, listarClientes, type ResultadoAnonimizar } from "../../api/clientes";
import { cargarCamposExtra } from "../../compartido/camposExtra";
import { pedirCierre } from "../../compartido/salidas";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { AvisoAnonimizado } from "./AnonimizarCliente";
import { errorDeCarga, Esqueleto, FalloDeCarga } from "./estadosClientes";
import { datoDeFila } from "./fechas";
import { FichaCliente, nombreVisible } from "./FichaCliente";
import { FormularioCliente } from "./FormularioCliente";
import { formatearTelefono, textoDeBusqueda } from "./telefono";
import "./clientes.css";

/** Cuánto se espera desde la última tecla antes de buscar. */
export const ESPERA_BUSQUEDA_MS = 250;

/** Lo que quedó para contar de la última acción sobre una ficha. */
type Aviso = { tipo: "unida"; ficha: string } | { tipo: "anonimizada"; resultado: ResultadoAnonimizar };

export function PaginaClientes() {
  const puedeEditar = usePermiso("manage_customers");
  const puedeAnonimizar = usePermiso("delete_customers");
  const puedeUnir = puedeEditar;
  const [consulta, setConsulta] = useSearchParams();
  const seleccionado = consulta.get("cliente");

  const [escrito, setEscrito] = useState("");
  const [buscado, setBuscado] = useState("");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [creando, setCreando] = useState(false);
  const [aviso, setAviso] = useState<Aviso | null>(null);
  // Unas notas que no se guardaron cuando su ficha ya se había cerrado: el texto dice de quién.
  const [falloDeNotas, setFalloDeNotas] = useState<string | null>(null);
  // Los campos accesorios los define cada local en sus ajustes; si no se pueden leer, no se ofrecen.
  const { carga: cargaExtras } = useCarga(cargarCamposExtra);
  const camposExtra = cargaExtras.estado === "lista" ? cargaExtras.datos : [];

  // `version` no se usa dentro: hace que `cargar` cambie y la lista se vuelva a pedir tras cada alta o edición.
  const cargar = useCallback(async () => {
    void version;
    try {
      const { clientes } = await listarClientes(textoDeBusqueda(buscado), offset);
      // Con la respuesta viaja lo que se buscó: el texto de "no encontramos" no se adelanta a los resultados.
      return { clientes, buscado };
    } catch (e) {
      throw errorDeCarga(e, "los clientes");
    }
  }, [buscado, offset, version]);
  const { carga, recargar } = useCarga(cargar);

  const buscar = useCallback((texto: string) => {
    setAviso(null);
    setOffset(0);
    setBuscado(texto);
  }, []);

  useEffect(() => {
    if (escrito.trim() === buscado) return;
    const espera = setTimeout(() => buscar(escrito.trim()), ESPERA_BUSQUEDA_MS);
    return () => clearTimeout(espera);
  }, [escrito, buscado, buscar]);

  // Un aviso es de una ficha: al abrir otra se olvida (se ajusta durante el render, sin mostrarlo ni un instante).
  const [fichaPrevia, setFichaPrevia] = useState(seleccionado);
  if (fichaPrevia !== seleccionado) {
    setFichaPrevia(seleccionado);
    if (seleccionado !== null && !(aviso?.tipo === "unida" && aviso.ficha === seleccionado)) setAviso(null);
  }

  // Al cerrar la ficha el foco vuelve a su fila (o al buscador si la fila ya no está).
  const filaACerrar = useRef<string | null>(null);
  const buscador = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const id = filaACerrar.current;
    if (seleccionado !== null || id === null) return;
    filaACerrar.current = null;
    const fila = [...document.querySelectorAll<HTMLElement>("[data-fila]")].find((f) => f.dataset["fila"] === id);
    (fila ?? buscador.current)?.focus();
  }, [seleccionado]);

  // Tras un alta el foco va al buscador: el botón que abrió la hoja puede desaparecer al volver a pedir la lista.
  const [altas, setAltas] = useState(0);
  useEffect(() => {
    if (altas > 0) buscador.current?.focus();
  }, [altas]);

  function seleccionar(id: string | null) {
    setConsulta(id === null ? {} : { cliente: id }, { replace: true });
  }

  function abrirAlta() {
    setAviso(null);
    setCreando(true);
  }

  const botonNuevo = (
    <button type="button" className="clientes-primario" onClick={abrirAlta}>
      Nuevo cliente
    </button>
  );
  const vacio =
    carga.estado === "lista" && carga.datos.clientes.length === 0 && carga.datos.buscado === "" && offset === 0;

  return (
    <section className="clientes-pagina" data-ficha={seleccionado !== null}>
      {falloDeNotas && (
        <p className="clientes-fallo-notas" role="alert">
          {falloDeNotas}
        </p>
      )}
      <div className="clientes-columna-lista">
        <div className="clientes-titulo">
          <h1>Clientes</h1>
          {puedeEditar && !vacio && botonNuevo}
        </div>
        {!puedeEditar && <p>Solo podés ver los clientes: modificarlos requiere un permiso que tu usuario no tiene.</p>}
        {/* Recién con la ficha cerrada: en el celular la lista no se ve antes y el aviso no podría tomar el foco. */}
        {aviso?.tipo === "anonimizada" && seleccionado === null && <AvisoAnonimizado resultado={aviso.resultado} />}
        <form
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            buscar(escrito.trim());
          }}
        >
          <input
            ref={buscador}
            type="search"
            className="clientes-buscador"
            aria-label="Buscar por nombre o teléfono"
            placeholder="Buscar por nombre o teléfono"
            data-foco-de-respaldo
            value={escrito}
            maxLength={100}
            onChange={(e) => setEscrito(e.target.value)}
          />
        </form>
        {carga.estado === "cargando" && <Esqueleto que="los clientes" />}
        {carga.estado === "error" && <FalloDeCarga mensaje={carga.mensaje} reintentar={recargar} />}
        {carga.estado === "lista" && (
          <>
            {carga.datos.clientes.length === 0 ? (
              <div className="clientes-vacio">
                {offset > 0 ? (
                  // Una página después de la última (la API no informa el total): hay clientes, pero no acá.
                  <p role="status">No hay más clientes.</p>
                ) : carga.datos.buscado === "" ? (
                  <>
                    <p>Todavía no hay clientes.</p>
                    {puedeEditar && vacio && botonNuevo}
                  </>
                ) : (
                  <>
                    <p role="status">No encontramos a «{carga.datos.buscado}».</p>
                    {puedeEditar && (
                      <button type="button" className="clientes-contorno" onClick={abrirAlta}>
                        Crear cliente
                      </button>
                    )}
                  </>
                )}
              </div>
            ) : (
              <ul className="clientes-lista" aria-label="Clientes">
                {carga.datos.clientes.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      className="clientes-fila"
                      data-fila={c.id}
                      aria-label={`Ver ${nombreVisible(c)}`}
                      aria-describedby={`cliente-datos-${c.id}`}
                      aria-current={c.id === seleccionado}
                      onClick={() => (c.id === seleccionado ? seleccionar(c.id) : pedirCierre(() => seleccionar(c.id)))}
                    >
                      <span className="clientes-datos">
                        <strong>{nombreVisible(c)}</strong>
                        <span id={`cliente-datos-${c.id}`}>
                          {c.phone ? formatearTelefono(c.phone) : "-"}
                          {!c.sin_cliente_identificable && ` · ${datoDeFila(c)}`}
                        </span>
                      </span>
                      <span aria-hidden="true">›</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {/* Con una sola página no hay a dónde moverse. */}
            {(offset > 0 || carga.datos.clientes.length >= LIMITE_CLIENTES) && (
              <div className="clientes-acciones">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - LIMITE_CLIENTES))}
                >
                  Anteriores
                </button>
                <button
                  type="button"
                  disabled={carga.datos.clientes.length < LIMITE_CLIENTES}
                  onClick={() => setOffset(offset + LIMITE_CLIENTES)}
                >
                  Siguientes
                </button>
              </div>
            )}
          </>
        )}
      </div>
      {seleccionado && (
        <FichaCliente
          key={seleccionado}
          id={seleccionado}
          camposExtra={camposExtra}
          puedeEditar={puedeEditar}
          puedeAnonimizar={puedeAnonimizar}
          puedeUnir={puedeUnir}
          unida={aviso?.tipo === "unida" && aviso.ficha === seleccionado}
          alCambiar={() => setVersion((v) => v + 1)}
          alAbrirHoja={() => setAviso(null)}
          alUnir={(r) => {
            setAviso({ tipo: "unida", ficha: r.cliente.id });
            setVersion((v) => v + 1);
            if (r.cliente.id !== seleccionado) seleccionar(r.cliente.id);
          }}
          alAnonimizar={(resultado) => {
            setAviso({ tipo: "anonimizada", resultado });
            setVersion((v) => v + 1);
            seleccionar(null);
          }}
          alFallarNotas={setFalloDeNotas}
          alCerrar={() =>
            pedirCierre(() => {
              setAviso(null);
              filaACerrar.current = seleccionado;
              seleccionar(null);
            })
          }
        />
      )}
      {puedeEditar && creando && (
        <FormularioCliente
          inicial={null}
          camposExtra={camposExtra}
          alGuardar={() => {
            setCreando(false);
            setAltas((n) => n + 1);
            setVersion((v) => v + 1);
          }}
          alDudar={() => {
            setCreando(false);
            setVersion((v) => v + 1);
          }}
          alCancelar={() => setCreando(false)}
          alVerExistente={() => setCreando(false)}
        />
      )}
    </section>
  );
}
