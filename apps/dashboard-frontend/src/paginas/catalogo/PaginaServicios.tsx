import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  borrarServicio,
  crearServicio,
  listarServicios,
  modificarServicio,
  type DatosServicio,
  type Servicio,
} from "../../api/catalogo";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { CargaDeSeccion, SinPermiso } from "../../compartido/EstadosDeSeccion";
import { formatearDinero } from "../../compartido/formato";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { HojaDeConfirmacion } from "../../compartido/HojaDeConfirmacion";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useListaYFormulario } from "../../compartido/useListaYFormulario";
import { usePermiso } from "../../compartido/usePermiso";
import { useSinSaber } from "../../compartido/useSinSaber";
import "../../compartido/ajustes.css";
import "../../compartido/listas.css";

const REGLAS_ERROR = [
  [/duraci/i, "duration_minutes"],
  [/precio/i, "price"],
] as const;

const escritoDe = (s: Servicio | null) => ({
  nombre: s?.name ?? "",
  duracion: s ? String(s.duration_minutes) : "",
  precio: s ? String(s.price) : "",
  activo: s?.is_active ?? true,
});

/** Los números se comparan como números: "030" no es distinto de 30. Vacío solo es igual a vacío. */
function mismoNumero(a: string, b: string): boolean {
  const [x, y] = [a.trim().replace(",", "."), b.trim().replace(",", ".")];
  return x === "" || y === "" ? x === y : Number(x) === Number(y);
}

interface PropsFormulario {
  inicial: Servicio | null;
  alCambiar: () => void;
  alBorrar: () => void;
  alVolver: () => void;
}

function FormularioServicio({ inicial, alCambiar, alBorrar, alVolver }: PropsFormulario) {
  // Lo último guardado: contra esto se compara para saber si hay cambios.
  const [registro, setRegistro] = useState(inicial);
  const [base, setBase] = useState(() => escritoDe(inicial));
  const [nombre, setNombre] = useState(base.nombre);
  const [duracion, setDuracion] = useState(base.duracion);
  const [precio, setPrecio] = useState(base.precio);
  const [activo, setActivo] = useState(base.activo);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);
  const [guardado, setGuardado] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [formulario, enfocar] = useFocoEnError<HTMLFormElement>();
  const duda = useSinSaber();
  const verLaLista = () => {
    alCambiar();
    alBorrar();
  };
  // Una respuesta que llega con el formulario ya cerrado no mueve nada en la pantalla.
  const abierto = useRef(true);
  useEffect(() => {
    abierto.current = true;
    return () => {
      abierto.current = false;
    };
  }, []);

  const hayCambios =
    nombre.trim() !== base.nombre.trim() ||
    !mismoNumero(duracion, base.duracion) ||
    !mismoNumero(precio, base.precio) ||
    activo !== base.activo;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setGuardado(false);
    const campos: Record<string, string> = {};
    const minutos = Number(duracion);
    const precioNormalizado = precio.trim().replace(",", ".");
    if (nombre.trim() === "") campos["name"] = "Ingresá el nombre del servicio";
    if (!/^\d+$/.test(duracion.trim()) || minutos < 1) campos["duration_minutes"] = "Ingresá una duración en minutos (entero mayor a 0)";
    if (!/^\d+(\.\d{1,2})?$/.test(precioNormalizado)) campos["price"] = "Ingresá un precio válido (por ejemplo 15000 o 15000,50)";
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      enfocar();
      return;
    }
    const datos: DatosServicio = {
      name: nombre.trim(),
      duration_minutes: minutos,
      price: precioNormalizado,
      is_active: activo,
    };
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      const respuesta = registro ? await modificarServicio(registro.id, datos) : await crearServicio(datos);
      setRegistro({ ...registro, ...respuesta, name: datos.name });
      setBase({ nombre, duracion, precio, activo });
      setGuardado(true);
      alCambiar();
    } catch (err) {
      setEnviando(false);
      if (duda.preguntar(err, listarServicios, verLaLista)) return;
      setErrores(erroresDeApi(err, { reglas: REGLAS_ERROR }));
    }
    setEnviando(false);
    enfocar();
  }

  async function borrar(id: string) {
    try {
      await borrarServicio(id);
    } catch (err) {
      if (!duda.preguntar(err, listarServicios, verLaLista)) return erroresDeApi(err).general;
      setBorrando(false);
      return null;
    }
    alCambiar();
    if (abierto.current) alBorrar();
    return null;
  }

  return (
    <FormularioDeSeccion seccion="Servicios" titulo={registro?.name ?? "Nuevo servicio"} alVolver={alVolver}>
      <AvisoDeCambios hayCambios={hayCambios} />
      <form ref={formulario} aria-label={registro ? "Editar servicio" : "Nuevo servicio"} onSubmit={(e) => void enviar(e)} onChange={() => setGuardado(false)} noValidate>
        <fieldset className="ajustes-tarjeta" disabled={enviando}>
          <Campo etiqueta="Nombre" error={errores.campos["name"]}>
            {(a) => <input {...a} value={nombre} maxLength={200} onChange={(e) => setNombre(e.target.value)} />}
          </Campo>
          <Campo etiqueta="Duración (minutos)" error={errores.campos["duration_minutes"]}>
            {(a) => <input {...a} inputMode="numeric" value={duracion} onChange={(e) => setDuracion(e.target.value)} />}
          </Campo>
          <Campo etiqueta="Precio" error={errores.campos["price"]}>
            {(a) => <input {...a} inputMode="decimal" value={precio} onChange={(e) => setPrecio(e.target.value)} />}
          </Campo>
          <label className="ui-casilla lista-casilla">
            <input type="checkbox" checked={activo} onChange={(e) => setActivo(e.target.checked)} />
            Activo (se ofrece a los clientes)
          </label>
        </fieldset>
        {errores.general && (
          <p data-resultado tabIndex={-1} role="alert" className="lista-error">
            {errores.general}
          </p>
        )}
        {guardado && (
          <p data-resultado tabIndex={-1} role="status">
            Guardado
          </p>
        )}
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? "Guardando…" : "Guardar"}
        </button>
      </form>
      {registro && (
        <button type="button" className="ajustes-enlace" disabled={enviando} onClick={() => setBorrando(true)}>
          Eliminar servicio
        </button>
      )}
      {duda.hoja}
      {borrando && registro && (
        <HojaDeConfirmacion
          titulo={`¿Eliminar ${registro.name}?`}
          confirmar="Sí, eliminar"
          alConfirmar={() => borrar(registro.id)}
          alCerrar={() => setBorrando(false)}
        />
      )}
    </FormularioDeSeccion>
  );
}

function Fila({ servicio }: { servicio: Servicio }) {
  return (
    <span className="lista-textos">
      <strong>{servicio.name}</strong>
      <small>
        {servicio.duration_minutes} min · {formatearDinero(servicio.price)}
        {servicio.is_active ? "" : " · pausado"}
      </small>
    </span>
  );
}

export function PaginaServicios() {
  const puedeEditar = usePermiso("edit_prices");
  const { carga, recargar } = useCarga(listarServicios);
  const { contenedor, ...lista } = useListaYFormulario();
  // Se guarda lo que se abrió: recargar la lista no cambia ni cierra el formulario.
  const [inicial, setInicial] = useState<Servicio | null>(null);

  function abrir(id: string, servicio: Servicio | null) {
    setInicial(servicio);
    lista.abrir(id);
  }

  function reintentar() {
    recargar();
    lista.enfocar("h1");
  }

  return (
    <div ref={contenedor}>
      {lista.abierto !== null ? (
        <FormularioServicio
          key={lista.abierto}
          inicial={inicial}
          alCambiar={recargar}
          alBorrar={() => lista.volver("h1")}
          alVolver={() => lista.volver()}
        />
      ) : (
        <section className="lista">
          <div className="lista-cabecera">
            <h1 tabIndex={-1}>Servicios</h1>
            {puedeEditar && carga.estado === "lista" && (
              <Boton data-fila="nuevo" onClick={() => abrir("nuevo", null)}>
                Nuevo servicio
              </Boton>
            )}
          </div>
          {!puedeEditar && <SinPermiso />}
          <CargaDeSeccion carga={carga} que="los servicios" reintentar={reintentar}>
            {(servicios) =>
              servicios.length === 0 ? (
                <p className="lista-vacio">Cargá tu primer servicio.</p>
              ) : (
                <ul className="lista-filas">
                  {servicios.map((s) => (
                    <li key={s.id}>
                      {puedeEditar ? (
                        <button type="button" className="lista-fila" data-fila={s.id} onClick={() => abrir(s.id, s)}>
                          <Fila servicio={s} />
                          <span aria-hidden="true">›</span>
                        </button>
                      ) : (
                        <div className="lista-fila">
                          <Fila servicio={s} />
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )
            }
          </CargaDeSeccion>
        </section>
      )}
    </div>
  );
}
