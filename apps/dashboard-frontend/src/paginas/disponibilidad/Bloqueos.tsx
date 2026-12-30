import { useCallback, useState, type FormEvent, type ReactNode } from "react";
import {
  borrarBloqueo,
  crearBloqueo,
  listarBloqueos,
  modificarBloqueo,
  type Bloqueo,
  type DatosBloqueo,
  type Profesional,
} from "../../api/catalogo";
import { AvisoDeCambios, HojaDePregunta } from "../../compartido/AvisoDeCambios";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { isoALocal, localAIso } from "../../compartido/formato";
import { pedirSalida } from "../../compartido/salidas";
import { Campo } from "../../compartido/ui/Campo";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Select } from "../../compartido/ui/Select";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { esIncierto, NO_SE_GUARDO, sinMotivo } from "./errores";
import { Cargado } from "./estados";
import { cuandoDelBloqueo } from "./fechasBloqueo";

const TODO_EL_LOCAL = "local";

interface PropsFormulario {
  profesionales: readonly Profesional[];
  inicial: Bloqueo | null;
  alGuardar: () => void;
  alBorrar: (id: string) => void;
  alVolver: () => void;
}

function FormularioBloqueo({ profesionales, inicial, alGuardar, alBorrar, alVolver }: PropsFormulario) {
  const [original] = useState(() => ({
    alcance: inicial?.professional_id ?? TODO_EL_LOCAL,
    desde: inicial ? isoALocal(inicial.start_at) : "",
    hasta: inicial ? isoALocal(inicial.end_at) : "",
    motivo: inicial?.reason ?? "",
  }));
  const [alcance, setAlcance] = useState(original.alcance);
  const [desde, setDesde] = useState(original.desde);
  const [hasta, setHasta] = useState(original.hasta);
  const [motivo, setMotivo] = useState(original.motivo);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);
  const [preguntaBorrado, setPreguntaBorrado] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();
  const ocupado = enviando || borrando;

  const hayCambios =
    alcance !== original.alcance || desde !== original.desde || hasta !== original.hasta || motivo.trim() !== original.motivo.trim();

  async function enviar(e: FormEvent) {
    e.preventDefault();
    const campos: Record<string, string> = {};
    if (desde === "") campos["start_at"] = "Ingresá cuándo empieza el bloqueo";
    if (hasta === "") campos["end_at"] = "Ingresá cuándo termina el bloqueo";
    if (desde !== "" && hasta !== "" && hasta <= desde) campos["end_at"] = "El fin debe ser posterior al inicio";
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      enfocar();
      return;
    }
    const base = { start_at: localAIso(desde), end_at: localAIso(hasta), reason: motivo.trim() === "" ? null : motivo.trim() };
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      if (inicial) {
        // El alcance (profesional o todo el local) no es editable: para cambiarlo se quita y se crea otro.
        await modificarBloqueo(inicial.id, base);
      } else {
        const datos: DatosBloqueo = { professional_id: alcance === TODO_EL_LOCAL ? null : alcance, ...base };
        await crearBloqueo(datos);
      }
      alGuardar();
    } catch (err) {
      setErrores(
        sinMotivo(err) && !esIncierto(err) ? { campos: {}, general: NO_SE_GUARDO } : erroresDeApi(err, { porDefecto: "end_at" }),
      );
      setEnviando(false);
      enfocar();
    }
  }

  async function borrar() {
    if (inicial === null) return;
    setErrores(SIN_ERRORES);
    setBorrando(true);
    try {
      await borrarBloqueo(inicial.id);
      alBorrar(inicial.id);
    } catch (err) {
      setPreguntaBorrado(false);
      setBorrando(false);
      setErrores({ campos: {}, general: erroresDeApi(err).general });
      enfocar();
    }
  }

  const titulo = inicial ? "Editar bloqueo" : "Nuevo bloqueo";

  return (
    <div ref={contenido}>
      <AvisoDeCambios hayCambios={hayCambios} />
      <button type="button" className="ajustes-enlace disp-volver" disabled={ocupado} onClick={() => pedirSalida(alVolver)}>
        ‹ Disponibilidad
      </button>
      <h1 tabIndex={-1} data-titulo>
        {titulo}
      </h1>
      <form aria-label={titulo} onSubmit={(e) => void enviar(e)} noValidate>
        <fieldset className="ajustes-tarjeta" disabled={ocupado}>
          <Select
            etiqueta="¿De quién?"
            error={errores.campos["professional_id"]}
            value={alcance}
            disabled={inicial !== null}
            onChange={(e) => setAlcance(e.target.value)}
          >
            <option value={TODO_EL_LOCAL}>Todo el local</option>
            {profesionales.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
          <Campo
            etiqueta="Desde"
            ayuda="Hora de Buenos Aires."
            error={errores.campos["start_at"]}
            type="datetime-local"
            value={desde}
            onChange={(e) => setDesde(e.target.value)}
          />
          <Campo
            etiqueta="Hasta"
            ayuda="Hora de Buenos Aires."
            error={errores.campos["end_at"]}
            type="datetime-local"
            value={hasta}
            onChange={(e) => setHasta(e.target.value)}
          />
          <Campo etiqueta="Motivo (opcional)" error={errores.campos["reason"]} value={motivo} maxLength={500} onChange={(e) => setMotivo(e.target.value)} />
        </fieldset>
        {errores.general && (
          <p data-resultado tabIndex={-1} role="alert" className="disp-error">
            {errores.general}
          </p>
        )}
        <button type="submit" className="ajustes-guardar" disabled={ocupado}>
          {enviando ? "Guardando…" : "Guardar bloqueo"}
        </button>
      </form>
      {inicial && (
        <button type="button" className="ajustes-enlace" disabled={ocupado} onClick={() => setPreguntaBorrado(true)}>
          Quitar bloqueo
        </button>
      )}
      {preguntaBorrado && (
        <HojaDePregunta
          titulo="¿Quitar este bloqueo?"
          confirmar={borrando ? "Borrando…" : "Sí, eliminar"}
          volver="Volver"
          ocupado={borrando}
          salir={() => void borrar()}
          seguir={() => setPreguntaBorrado(false)}
        />
      )}
    </div>
  );
}

interface Props {
  profesionales: readonly Profesional[];
  puedeEditar: boolean;
  /** Título y selector de la sección: el formulario de un bloqueo los reemplaza. */
  cabecera: ReactNode;
}

interface Vista {
  /** El bloqueo en el formulario; `null` en la lista. */
  abierto: Bloqueo | "nuevo" | null;
  guardado: boolean;
  /** Cambia después de cada guardado o borrado, para volver a leer la lista desde cero. */
  version: number;
}

/** Bloqueos vigentes o futuros (feriados, vacaciones): de un profesional o de todo el local. */
export function Bloqueos({ profesionales, puedeEditar, cabecera }: Props) {
  // Se fija al montar: recalcular `ahora` en cada render cambiaría `cargar` y recargaría en bucle.
  const [ahora] = useState(() => new Date());
  const cargar = useCallback(() => listarBloqueos(ahora), [ahora]);
  const [vista, setVista] = useState<Vista>({ abierto: null, guardado: false, version: 0 });
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();
  const { abierto } = vista;

  const nombreDe = (id: string | null) =>
    id === null ? "Todo el local" : (profesionales.find((p) => p.id === id)?.name ?? "Profesional");

  function abrir(bloqueo: Bloqueo | "nuevo") {
    setVista((v) => ({ ...v, abierto: bloqueo, guardado: false }));
    enfocar("[data-titulo]");
  }

  return (
    <div ref={contenido}>
      {abierto !== null && (
        <FormularioBloqueo
          profesionales={profesionales}
          inicial={abierto === "nuevo" ? null : abierto}
          alVolver={() => {
            setVista((v) => ({ ...v, abierto: null }));
            enfocar(abierto === "nuevo" ? "[data-nuevo]" : `[data-bloqueo="${abierto.id}"]`);
          }}
          alGuardar={() => {
            setVista((v) => ({ abierto: null, guardado: true, version: v.version + 1 }));
            enfocar("[data-resultado]");
          }}
          alBorrar={() => {
            setVista((v) => ({ abierto: null, guardado: false, version: v.version + 1 }));
            enfocar("[data-nuevo]");
          }}
        />
      )}
      {/* La lista sigue montada: volver sin guardar no la pide de nuevo. */}
      <div hidden={abierto !== null}>
        {cabecera}
        <div className="disp-titulo-lista">
          <h2>Feriados y vacaciones</h2>
          {puedeEditar && (
            <button type="button" className="disp-nuevo" data-nuevo onClick={() => abrir("nuevo")}>
              Nuevo bloqueo
            </button>
          )}
        </div>
        {vista.guardado && (
          <p data-resultado tabIndex={-1} role="status">
            Guardado
          </p>
        )}
        <Cargado key={vista.version} cargar={cargar} que="los bloqueos">
          {(bloqueos) =>
            bloqueos.length === 0 ? (
              <EstadoVacio titulo="No hay bloqueos cargados." />
            ) : (
              <ul className="disp-bloqueos" aria-label="Bloqueos">
                {bloqueos.map((b) => {
                  const texto = (
                    <span className="disp-bloqueo-texto">
                      <b>{cuandoDelBloqueo(b.start_at, b.end_at)}</b>
                      <small>
                        {nombreDe(b.professional_id)}
                        {b.reason ? ` · ${b.reason}` : ""}
                      </small>
                    </span>
                  );
                  return (
                    <li key={b.id}>
                      {puedeEditar ? (
                        <button type="button" className="disp-bloqueo" data-bloqueo={b.id} onClick={() => abrir(b)}>
                          {texto}
                          <span aria-hidden="true">›</span>
                        </button>
                      ) : (
                        <div className="disp-bloqueo">{texto}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )
          }
        </Cargado>
      </div>
    </div>
  );
}
