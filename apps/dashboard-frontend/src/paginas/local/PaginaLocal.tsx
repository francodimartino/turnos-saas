import { useId, useState, type FormEvent } from "react";
import { guardarSettings, leerSettings, type SettingsLocal } from "../../api/catalogo";
import { AVISO_DATOS_SENSIBLES } from "../../compartido/datosSensibles";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { camposExtraDe, type CampoExtra } from "../../compartido/camposExtra";
import { ErrorApi } from "../../api/cliente";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { useCarga } from "../../compartido/useCarga";
import { useSinSaber } from "../../compartido/useSinSaber";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { useEsOwner, usePermiso } from "../../compartido/usePermiso";
import "../../compartido/ajustes.css";
import "./local.css";

const CLAVE_HORAS = "booking_approval_timeout_hours";
const CLAVE_ANTICIPACION = "booking_max_advance_days";
const ANTICIPACION_POR_DEFECTO = 90;
const NO_SE_GUARDO = "No se guardó. Probá de nuevo.";

function texto(valor: unknown): string {
  return typeof valor === "string" ? valor : "";
}

const mismos = (a: CampoExtra[], b: CampoExtra[]) => JSON.stringify(a) === JSON.stringify(b);

interface PropsFormulario {
  settings: SettingsLocal;
  puedeEditar: boolean;
  esOwner: boolean;
  /** Se volvió a leer lo guardado: el formulario arranca de nuevo desde ahí. */
  alRever: (leido: SettingsLocal) => void;
}

function FormularioLocal({ settings, puedeEditar, esOwner, alRever }: PropsFormulario) {
  // Lo último guardado: contra esto se compara para saber qué cambió.
  const duda = useSinSaber();
  const [base, setBase] = useState(settings);
  const [direccion, setDireccion] = useState(texto(settings["local_direccion"]));
  const [horarios, setHorarios] = useState(texto(settings["local_horarios"]));
  const [contacto, setContacto] = useState(texto(settings["local_contacto"]));
  const [horas, setHoras] = useState(settings[CLAVE_HORAS] == null ? "" : String(settings[CLAVE_HORAS]));
  const anticipacionActual = typeof base[CLAVE_ANTICIPACION] === "number" ? String(base[CLAVE_ANTICIPACION]) : String(ANTICIPACION_POR_DEFECTO);
  const [anticipacion, setAnticipacion] = useState(anticipacionActual);
  const [extras, setExtras] = useState<CampoExtra[]>(camposExtraDe(settings["end_customer_extra_fields"]));
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);
  const [guardado, setGuardado] = useState(false);
  const [formulario, enfocarError] = useFocoEnError<HTMLFormElement>();
  // Datos adicionales cuyo identificador está vacío o repetido.
  const [extrasMal, setExtrasMal] = useState<number[]>([]);
  const idErrorExtras = useId();

  const extrasLimpios = extras.map((x) => ({ key: x.key.trim(), label: x.label.trim() }));

  // Solo se envía lo que cambió: el backend mezcla claves de primer nivel y `null` borra la clave.
  function cambiosPendientes(): SettingsLocal {
    const cambios: SettingsLocal = {};
    const textoCambio = (clave: string, nuevo: string) => {
      if (nuevo.trim() !== texto(base[clave])) cambios[clave] = nuevo.trim() === "" ? null : nuevo.trim();
    };
    textoCambio("local_direccion", direccion);
    textoCambio("local_horarios", horarios);
    textoCambio("local_contacto", contacto);
    // Los números se comparan como números: "024" no es distinto de 24.
    const numero = (escrito: string) => (escrito.trim() === "" ? null : Number(escrito.trim()));
    if (numero(horas) !== (base[CLAVE_HORAS] == null ? null : Number(base[CLAVE_HORAS]))) cambios[CLAVE_HORAS] = numero(horas);
    if (esOwner && numero(anticipacion) !== Number(anticipacionActual)) cambios[CLAVE_ANTICIPACION] = Number(anticipacion.trim());
    const extrasConLabel = extrasLimpios.map((x) => ({ key: x.key, label: x.label === "" ? x.key : x.label }));
    if (!mismos(extrasConLabel, camposExtraDe(base["end_customer_extra_fields"]))) {
      cambios["end_customer_extra_fields"] = extrasConLabel.length === 0 ? null : extrasConLabel;
    }
    return cambios;
  }

  const hayCambios = puedeEditar && Object.keys(cambiosPendientes()).length > 0;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setGuardado(false);
    const campos: Record<string, string> = {};
    const horasLimpias = horas.trim();
    if (horasLimpias !== "" && !/^\d+$/.test(horasLimpias)) campos[CLAVE_HORAS] = "Ingresá un número entero de horas";
    else if (horasLimpias !== "" && (Number(horasLimpias) < 1 || Number(horasLimpias) > 168))
      campos[CLAVE_HORAS] = "Ingresá un número de horas entre 1 y 168";
    const anticipacionLimpia = anticipacion.trim();
    if (esOwner) {
      if (!/^\d+$/.test(anticipacionLimpia)) campos[CLAVE_ANTICIPACION] = "Ingresá un número entero de días entre 1 y 365";
      else if (Number(anticipacionLimpia) < 1 || Number(anticipacionLimpia) > 365)
        campos[CLAVE_ANTICIPACION] = "Ingresá un número de días entre 1 y 365";
    }
    if (extrasLimpios.some((x) => x.key === "")) campos["end_customer_extra_fields"] = "Cada dato adicional necesita un identificador";
    if (new Set(extrasLimpios.map((x) => x.key)).size !== extrasLimpios.length) campos["end_customer_extra_fields"] = "Los identificadores no pueden repetirse";
    setExtrasMal(extrasLimpios.flatMap((x, i) => (x.key === "" || extrasLimpios.findIndex((y) => y.key === x.key) !== i ? [i] : [])));
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      enfocarError();
      return;
    }

    const cambios = cambiosPendientes();
    if (Object.keys(cambios).length === 0) {
      setErrores({ campos: {}, general: "No hay cambios para guardar" });
      return;
    }

    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      const respuesta = await guardarSettings(cambios);
      setBase(respuesta.settings);
      setGuardado(true);
      enfocarError();
    } catch (err) {
      if (err instanceof ErrorApi && err.codigo === "anticipacion_maxima_invalida") {
        setErrores({ campos: { [CLAVE_ANTICIPACION]: err.message }, general: null });
        enfocarError();
        return;
      }
      let leido: SettingsLocal | undefined;
      const releer = async () => {
        leido = (await leerSettings()).settings;
      };
      if (duda.preguntar(err, releer, () => leido && alRever(leido))) return;
      // Lo que no es de un campo, de permisos ni de datos en uso se cuenta igual para todos: no se guardó.
      const propios = erroresDeApi(err, { porDefecto: CLAVE_HORAS });
      const conMotivo = err instanceof ErrorApi && (err.codigo === "en_uso" || err.estado === 403);
      setErrores(Object.keys(propios.campos).length > 0 || conMotivo ? propios : { campos: {}, general: NO_SE_GUARDO });
      enfocarError();
    } finally {
      setEnviando(false);
    }
  }

  function cambiarExtra(i: number, parte: Partial<CampoExtra>) {
    setExtras((actuales) => actuales.map((x, j) => (j === i ? { ...x, ...parte } : x)));
  }

  return (
    <form ref={formulario} aria-label="Datos del local" onSubmit={(e) => void enviar(e)} onChange={() => setGuardado(false)} noValidate>
      <AvisoDeCambios hayCambios={hayCambios} />
      {duda.hoja}
      <fieldset className="ajustes-tarjeta" disabled={!puedeEditar || enviando}>
        <Campo etiqueta="Dirección" error={errores.campos["local_direccion"]}>
          {(a) => <input {...a} value={direccion} maxLength={300} onChange={(e) => setDireccion(e.target.value)} />}
        </Campo>
        <Campo etiqueta="Horarios de atención" ayuda="Texto que el asistente le informa al cliente." error={errores.campos["local_horarios"]}>
          {(a) => <textarea {...a} value={horarios} maxLength={1000} onChange={(e) => setHorarios(e.target.value)} />}
        </Campo>
        <Campo etiqueta="Contacto" error={errores.campos["local_contacto"]}>
          {(a) => <input {...a} value={contacto} maxLength={300} onChange={(e) => setContacto(e.target.value)} />}
        </Campo>
        <Campo
          etiqueta="Horas para aprobar un turno"
          ayuda="Entre 1 y 168. Si nadie aprueba en ese plazo, la solicitud vence. Vacío: 24 horas."
          error={errores.campos[CLAVE_HORAS]}
        >
          {(a) => <input {...a} inputMode="numeric" value={horas} onChange={(e) => setHoras(e.target.value)} />}
        </Campo>
        {esOwner && (
          <Campo
            etiqueta="Anticipación máxima de reserva (días)"
            ayuda="Entre 1 y 365. Hasta cuántos días antes puede reservar un cliente. Por defecto: 90 días."
            error={errores.campos[CLAVE_ANTICIPACION]}
          >
            {(a) => <input {...a} inputMode="numeric" value={anticipacion} onChange={(e) => setAnticipacion(e.target.value)} />}
          </Campo>
        )}

      </fieldset>
      <fieldset className="ajustes-tarjeta" disabled={!puedeEditar || enviando}>
        <div className="ajustes-pila local-extras" role="group" aria-label="Datos adicionales de clientes">
          <h2>Datos adicionales de clientes</h2>
          <p>Campos extra que se piden o cargan al registrar a un cliente. Por ejemplo: cómo nos conoció. {AVISO_DATOS_SENSIBLES}</p>
          {extras.map((x, i) => (
            <div className="local-extra" key={i}>
              <input
                aria-label={`Identificador del dato ${i + 1}`}
                aria-invalid={(errores.campos["end_customer_extra_fields"] !== undefined && extrasMal.includes(i)) || undefined}
                aria-describedby={errores.campos["end_customer_extra_fields"] !== undefined && extrasMal.includes(i) ? idErrorExtras : undefined}
                value={x.key} onChange={(e) => cambiarExtra(i, { key: e.target.value })} />
              <input aria-label={`Nombre del dato ${i + 1}`} value={x.label} onChange={(e) => cambiarExtra(i, { label: e.target.value })} />
              <button type="button" className="ajustes-enlace" onClick={() => { setGuardado(false); setExtrasMal([]); setExtras((a) => a.filter((_, j) => j !== i)); enfocarError(".local-agregar"); }}>
                Quitar dato {i + 1}
              </button>
            </div>
          ))}
          {errores.campos["end_customer_extra_fields"] && <p id={idErrorExtras} role="alert">
              {errores.campos["end_customer_extra_fields"]}
            </p>}
          <button type="button" className="ajustes-secundario local-agregar" onClick={() => { setGuardado(false); setExtras((a) => [...a, { key: "", label: "" }]); }}>
            Agregar dato adicional
          </button>
        </div>
      </fieldset>
      {errores.general && <p data-resultado tabIndex={-1} role="alert">{errores.general}</p>}
      {guardado && <p data-resultado tabIndex={-1} role="status">Guardado</p>}
      {puedeEditar && (
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? "Guardando…" : "Guardar"}
        </button>
      )}
    </form>
  );
}

export function PaginaLocal() {
  const puedeEditar = usePermiso("manage_schedule");
  const esOwner = useEsOwner();
  const { carga, recargar } = useCarga(leerSettings);
  // Lo que se volvió a leer tras un guardado sin respuesta: el formulario arranca de nuevo desde ahí.
  const [releido, setReleido] = useState<{ settings?: SettingsLocal; vuelta: number }>({ vuelta: 0 });
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1 tabIndex={-1} data-foco-de-respaldo>
        Datos del local
      </h1>
      {!puedeEditar && <p>Solo podés ver los datos del local: modificarlos requiere un permiso que tu usuario no tiene.</p>}
      <EstadoDeCarga carga={carga} reintentar={recargar}>
        {({ settings }) => <FormularioLocal
              key={releido.vuelta}
              settings={releido.settings ?? settings}
              puedeEditar={puedeEditar}
              esOwner={esOwner}
              alRever={(leido) => setReleido((r) => ({ settings: leido, vuelta: r.vuelta + 1 }))}
            />}
      </EstadoDeCarga>
    </section>
  );
}
