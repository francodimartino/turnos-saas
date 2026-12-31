import { useCallback, useEffect, useRef, useState } from "react";
import { borrarRegla, crearRegla, listarReglas, modificarRegla, type ReglaDisponibilidad } from "../../api/catalogo";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { erroresDeApi } from "../../compartido/errores";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useSinSaber } from "../../compartido/useSinSaber";
import { NO_SE_GUARDO, sinMotivo } from "./errores";
import { Cargado } from "./estados";
import {
  aFranja,
  adoptar,
  conDiaEncendido,
  DIAS,
  DIAS_CORTOS,
  franjasDelDia,
  HORARIO_INICIAL,
  hayPendientes,
  ORDEN_SEMANA,
  pendientes,
  rebasar,
  rotuloDe,
  textoDelCruce,
  type Cruce,
  type Franja,
} from "./franjas";
import { HojaFranja } from "./HojaFranja";

const REGLAS_ERROR = [
  [/fin|inicio/i, "end_time"],
  [/d[ií]a/i, "day_of_week"],
] as const;

interface Abierta {
  franja: Franja;
  nueva: boolean;
  errores: Record<string, string>;
}

type Resultado = { tipo: "status" | "alert"; texto: string; cruces?: Cruce[] } | null;

interface Props {
  profesionalId: string;
  puedeEditar: boolean;
  /** Mientras se guarda no se puede cambiar de profesional ni de pestaña. */
  alOcupar: (ocupado: boolean) => void;
}

function Semana({ profesionalId, puedeEditar, alOcupar, reglas }: Props & { reglas: ReglaDisponibilidad[] }) {
  const [base, setBase] = useState(() => reglas.map(aFranja));
  const [borrador, setBorrador] = useState(base);
  const [abierta, setAbierta] = useState<Abierta | null>(null);
  const [hojaConCambios, setHojaConCambios] = useState(false);
  const [resultado, setResultado] = useState<Resultado>(null);
  const [enviando, setEnviando] = useState(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();
  const nuevas = useRef(0);
  // Un guardado falló y no se pudo volver a leer: antes de repetir pedidos hay que saber qué quedó.
  const sinLeer = useRef(false);
  const nuevaClave = () => `nueva-${++nuevas.current}`;
  const cambiosDeLaHoja = useCallback((hay: boolean) => setHojaConCambios(hay), []);

  useEffect(() => () => alOcupar(false), [alOcupar]);

  const hayCambios = puedeEditar && hayPendientes(pendientes(borrador, base));

  function cambiar(nuevo: Franja[]) {
    setResultado(null);
    setBorrador(nuevo);
  }

  function abrir(franja: Franja, nueva: boolean) {
    setResultado(null);
    setAbierta({ franja, nueva, errores: {} });
  }

  function listo(franja: Franja) {
    const esta = borrador.some((f) => f.clave === franja.clave);
    cambiar(adoptar(esta ? borrador.map((f) => (f.clave === franja.clave ? franja : f)) : [...borrador, franja], base));
    setAbierta(null);
    enfocar(`[data-franja="${franja.clave}"]`);
  }

  function quitar(franja: Franja) {
    cambiar(borrador.filter((f) => f.clave !== franja.clave));
    setAbierta(null);
    enfocar(`[data-otro="${franja.dia}"]`);
  }

  const leer = async () => (await listarReglas(profesionalId)).map(aFranja);

  const duda = useSinSaber();

  async function guardar() {
    let guardado = base;
    let escrito = borrador;
    if (sinLeer.current) {
      ocupar(true);
      let ahora: Franja[];
      try {
        ahora = await leer();
      } catch {
        ocupar(false);
        setResultado({ tipo: "alert", texto: NO_SE_GUARDO });
        enfocar();
        return;
      }
      sinLeer.current = false;
      const junto = rebasar(borrador, base, ahora);
      guardado = ahora;
      escrito = junto.borrador;
      setBase(guardado);
      setBorrador(escrito);
      if (junto.cruces.length > 0) {
        ocupar(false);
        setResultado({ tipo: "alert", texto: NO_SE_GUARDO, cruces: junto.cruces });
        enfocar();
        return;
      }
    }
    const porHacer = pendientes(escrito, guardado);
    if (!hayPendientes(porHacer)) {
      ocupar(false);
      // Si venía de un guardado fallido y ya no queda nada por mandar, es que había entrado.
      setResultado({ tipo: "status", texto: hayPendientes(pendientes(borrador, base)) ? "Guardado" : "No hay cambios para guardar" });
      enfocar();
      return;
    }
    setResultado(null);
    ocupar(true);
    let actual: Franja | null = null;
    const cuerpo = (f: Franja) => ({ day_of_week: f.dia, start_time: f.desde, end_time: f.hasta });
    try {
      // Las bajas van al final: si algo falla a mitad de camino, el profesional no se queda sin horarios.
      for (const f of porHacer.altas) {
        actual = f;
        const creada = await crearRegla({ professional_id: profesionalId, ...cuerpo(f) });
        guardado = [...guardado, { ...f, clave: creada.id, id: creada.id }];
        escrito = escrito.map((x) => (x.clave === f.clave ? { ...x, id: creada.id } : x));
      }
      for (const f of porHacer.cambios) {
        actual = f;
        await modificarRegla(f.id!, cuerpo(f));
        guardado = guardado.map((x) => (x.id === f.id ? { ...f, clave: x.clave } : x));
      }
      actual = null;
      for (const f of porHacer.bajas) {
        await borrarRegla(f.id!);
        guardado = guardado.filter((x) => x.id !== f.id);
      }
      setBase(guardado);
      setBorrador(escrito);
      setResultado({ tipo: "status", texto: "Guardado" });
      enfocar();
    } catch (err) {
      await contarFalla(err, actual, escrito, guardado);
    } finally {
      ocupar(false);
    }
  }

  function ocupar(si: boolean) {
    setEnviando(si);
    alOcupar(si);
  }

  async function contarFalla(err: unknown, franja: Franja | null, escrito: Franja[], guardado: Franja[]) {
    // Se vuelve a leer lo guardado: así reintentar no repite lo que ya entró.
    let ahora: Franja[] | null = null;
    try {
      ahora = await leer();
    } catch {
      // Sin lectura, queda lo que respondió cada pedido; se vuelve a leer antes de reintentar.
      sinLeer.current = true;
    }
    const nuevaBase = ahora ?? guardado;
    const { borrador: nuevoBorrador, cruces } =
      ahora === null ? { borrador: escrito, cruces: [] } : rebasar(escrito, guardado, ahora);
    setBase(nuevaBase);
    setBorrador(nuevoBorrador);
    if (ahora !== null && cruces.length === 0 && !hayPendientes(pendientes(nuevoBorrador, nuevaBase))) {
      setResultado({ tipo: "status", texto: "Guardado" });
      enfocar();
      return;
    }
    // Sin respuesta clara no se afirma nada ni se ofrece repetir hasta mirar cómo quedó.
    let leidas: Franja[] | undefined;
    const ver = async () => {
      leidas = await leer();
    };
    const verComoQuedo = () => {
      if (!leidas) return;
      sinLeer.current = false;
      const junto = rebasar(nuevoBorrador, nuevaBase, leidas);
      setBase(leidas);
      setBorrador(junto.borrador);
      // Ya leído, sí se puede decir: entró todo o algo quedó sin guardar.
      const cruzados = junto.cruces.length > 0 ? junto.cruces : cruces;
      if (cruzados.length === 0 && !hayPendientes(pendientes(junto.borrador, leidas))) setResultado({ tipo: "status", texto: "Guardado" });
      else setResultado({ tipo: "alert", texto: NO_SE_GUARDO, cruces: cruzados });
      enfocar();
    };
    if (duda.preguntar(err, ver, verComoQuedo)) return;
    const propios = erroresDeApi(err, { reglas: REGLAS_ERROR });
    const marcada = nuevoBorrador.find((f) => f.clave === franja?.clave);
    if (!sinMotivo(err) && marcada !== undefined && Object.keys(propios.campos).length > 0) {
      setAbierta({ franja: marcada, nueva: false, errores: propios.campos });
      if (cruces.length > 0) setResultado({ tipo: "alert", texto: NO_SE_GUARDO, cruces });
      return;
    }
    const texto = propios.general ?? Object.values(propios.campos)[0] ?? NO_SE_GUARDO;
    setResultado({ tipo: "alert", texto, cruces });
    enfocar();
  }

  return (
    <div ref={contenido} role="region" aria-label="Horarios semanales">
      <AvisoDeCambios hayCambios={hayCambios || hojaConCambios} />
      {duda.hoja}
      {base.length === 0 && <p>Este profesional no tiene horarios cargados: no se le ofrecen turnos.</p>}
      <ul className="disp-semana">
        {ORDEN_SEMANA.map((dia) => {
          const franjas = franjasDelDia(borrador, dia);
          const atiende = franjas.length > 0;
          const rotulo = (
            <>
              {/* Sin permiso no hay interruptor con nombre: el día va escrito entero para quien no ve. */}
              {!puedeEditar && <span className="ui-solo-lectores">{DIAS[dia]}</span>}
              <b aria-hidden="true">{DIAS_CORTOS[dia]}</b>
              <small>{atiende ? "Sí" : "No"}</small>
            </>
          );
          return (
            <li key={dia} aria-label={DIAS[dia]}>
              {puedeEditar ? (
                <button
                  type="button"
                  role="switch"
                  aria-checked={atiende}
                  aria-label={`Atiende el ${DIAS[dia].toLowerCase()}`}
                  className="disp-dia"
                  disabled={enviando}
                  onClick={() =>
                    cambiar(atiende ? borrador.filter((f) => f.dia !== dia) : conDiaEncendido(borrador, base, dia, nuevaClave()))
                  }
                >
                  {rotulo}
                </button>
              ) : (
                <span className="disp-dia">{rotulo}</span>
              )}
              <div className="disp-franjas">
                {!atiende && <span className="disp-sin-atencion">No atiende</span>}
                {franjas.map((f) =>
                  puedeEditar ? (
                    <button
                      key={f.clave}
                      type="button"
                      className="disp-franja"
                      data-franja={f.clave}
                      aria-label={`${rotuloDe(f)}, ${DIAS[dia].toLowerCase()}`}
                      disabled={enviando}
                      onClick={() => abrir(f, false)}
                    >
                      {rotuloDe(f)}
                    </button>
                  ) : (
                    <span key={f.clave} className="disp-franja">
                      {rotuloDe(f)}
                    </span>
                  ),
                )}
                {puedeEditar && (
                  <button
                    type="button"
                    className="disp-otro"
                    data-otro={dia}
                    aria-label={`+ Otro horario, ${DIAS[dia].toLowerCase()}`}
                    disabled={enviando}
                    onClick={() => abrir({ clave: nuevaClave(), id: null, dia, ...HORARIO_INICIAL }, true)}
                  >
                    + Otro horario
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {resultado && (
        <div data-resultado tabIndex={-1} role={resultado.tipo} className={resultado.tipo === "alert" ? "disp-error" : undefined}>
          <p>{resultado.texto}</p>
          {resultado.cruces?.map((c, i) => <p key={i}>{textoDelCruce(c)}</p>)}
        </div>
      )}
      {puedeEditar && (
        <button type="button" className="ajustes-guardar" disabled={enviando} onClick={() => void guardar()}>
          {enviando ? "Guardando…" : "Guardar horarios"}
        </button>
      )}
      {abierta && (
        <HojaFranja
          key={abierta.franja.clave}
          franja={abierta.franja}
          nueva={abierta.nueva}
          erroresDelServidor={abierta.errores}
          alListo={listo}
          alQuitar={() => quitar(abierta.franja)}
          alCerrar={() => setAbierta(null)}
          alCambiar={cambiosDeLaHoja}
        />
      )}
    </div>
  );
}

/**
 * Horario semanal de un profesional: en qué franjas de cada día atiende (hora local del negocio). Se edita sobre la
 * pantalla y "Guardar horarios" manda un pedido por cada franja agregada, cambiada o quitada.
 */
export function ReglasSemanales(props: Props) {
  const { profesionalId } = props;
  const cargar = useCallback(() => listarReglas(profesionalId), [profesionalId]);
  return (
    <Cargado cargar={cargar} que="los horarios">
      {(reglas) => <Semana {...props} reglas={reglas} />}
    </Cargado>
  );
}
