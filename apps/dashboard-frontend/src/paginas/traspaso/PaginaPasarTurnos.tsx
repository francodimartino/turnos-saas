import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { leerTodosLosTurnosFuturos, leerTurnosFuturos, type TurnoFuturo } from "../../api/bajas";
import { listarProfesionales } from "../../api/catalogo";
import { ErrorApi } from "../../api/cliente";
import { cancelarTurno, rechazarTurno } from "../../api/turnos";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { usePuedeResolver } from "../../compartido/bajas/usePuedeResolver";
import { turnos as cuantosTurnos } from "../../compartido/bajas/textos";
import { SinPermiso } from "../../compartido/EstadosDeSeccion";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { HojaDeConfirmacion } from "../../compartido/HojaDeConfirmacion";
import { avisoDeResultado, textoError } from "../../compartido/turnos/errores";
import { diaDe, horaDe } from "../../compartido/turnos/fechas";
import { Boton } from "../../compartido/ui/Boton";
import { clases } from "../../compartido/ui/clases";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import { Hoja } from "../../compartido/ui/Hoja";
import { Chip } from "../../compartido/ui/Pastilla";
import { useCarga } from "../../compartido/useCarga";
import { useEnLinea } from "../../compartido/useEnLinea";
import { quedoSinSaber, useSinSaber } from "../../compartido/useSinSaber";
import { diaLargo, diaMesYHora } from "./fechas";
import { asignacionesDe, candidatos, pasarEnTandas, sinAviso, type Elegidos } from "./traspaso";
import "../../compartido/ajustes.css";
import "../../compartido/bajas/bajas.css";
import "../../compartido/turnos/turnos.css";
import "./traspaso.css";

const SIN_CONEXION = "Sin conexión. Para pasar turnos necesitás internet.";
/** Motivos que volver a calcular quién está libre no deja ver: sin decirlo, se repetiría sin entender. */
const TOPE_DIARIO = "Ya se pasó varias veces hoy. Probá mañana.";

interface Datos {
  nombre: string;
  turnos: TurnoFuturo[];
}

/** Lo que se dice después de pasar, cancelar o rechazar. */
interface Resultado {
  /** La primera línea es la buena noticia; el resto, lo que no salió. */
  hechos: string[];
  /** Las líneas cuentan un envío: sin turnos que queden, alcanza con el "Listo". */
  deEnvio: boolean;
  avisos: string[];
  /** Turnos que no se pudieron pasar por el tope del día. */
  conTope: ReadonlySet<string>;
}

const SIN_TOPE: ReadonlySet<string> = new Set();

export function PaginaPasarTurnos() {
  const puede = usePuedeResolver();
  const { profesionalId } = useParams();
  if (!profesionalId) return <Navigate to="/profesionales" replace />;
  if (puede) return <PasarTurnos key={profesionalId} profesionalId={profesionalId} />;
  return (
    <section className="ajustes">
      <h1>Turnos sin resolver</h1>
      <SinPermiso />
    </section>
  );
}

function PasarTurnos({ profesionalId }: { profesionalId: string }) {
  const navegar = useNavigate();
  const [consulta, setConsulta] = useSearchParams();
  // Desde el detalle de un turno se entra con ese solo; si ya no es de esta persona, se ven todos.
  const turnoPedido = consulta.get("turno");
  const cargar = useCallback(async (): Promise<Datos> => {
    const [profesionales, uno] = await Promise.all([
      listarProfesionales(),
      turnoPedido === null ? null : leerTurnosFuturos(profesionalId, { turnoId: turnoPedido }),
    ]);
    const turnos = uno !== null && uno.turnos.length > 0 ? uno.turnos : await leerTodosLosTurnosFuturos(profesionalId);
    const nombre = profesionales.find((p) => p.id === profesionalId)?.name;
    if (nombre === undefined) throw new ErrorApi(404, "profesional_no_encontrado", "No encontramos esa persona.");
    return { nombre, turnos };
  }, [profesionalId, turnoPedido]);
  const { carga, recargar } = useCarga(cargar);

  // Lo último que se vio: mientras se vuelve a pedir, la pantalla no se vacía.
  const [datos, setDatos] = useState<Datos | null>(null);
  const [vista, setVista] = useState(carga);
  if (vista !== carga) {
    setVista(carga);
    if (carga.estado === "lista") setDatos(carga.datos);
  }

  const [elegidos, setElegidos] = useState<Elegidos>({});
  const [preguntando, setPreguntando] = useState(false);
  const [pasando, setPasando] = useState(false);
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [quitando, setQuitando] = useState<TurnoFuturo | null>(null);
  const [motivo, setMotivo] = useState("");
  const duda = useSinSaber();
  const enLinea = useEnLinea();
  const ocupado = useRef(false);
  const cajaDeResultado = useRef<HTMLDivElement>(null);
  const [enfocar, setEnfocar] = useState(0);
  useEffect(() => {
    if (enfocar > 0) cajaDeResultado.current?.focus();
  }, [enfocar]);
  const idTodos = useId();

  const lista = datos?.turnos ?? [];
  const asignaciones = asignacionesDe(lista, elegidos);
  const varios = lista.length > 1;
  const personas = candidatos(lista);
  const nadie = lista.length > 0 && personas.length === 0;
  const agrupado = varios && !nadie;

  /** La lista completa otra vez; si venía con un solo turno, se ven todos. */
  async function releer(): Promise<Datos> {
    const turnos = await leerTodosLosTurnosFuturos(profesionalId);
    const nuevos = { nombre: datos?.nombre ?? "", turnos };
    setDatos(nuevos);
    setElegidos({});
    if (turnoPedido !== null) setConsulta({}, { replace: true });
    return nuevos;
  }

  function mostrar(r: Resultado) {
    setResultado(r);
    setEnfocar((n) => n + 1);
  }

  /** "Pasamos k de n." y lo que quedó: nunca da por pasado algo sin confirmación. */
  function contar(nombre: string, pasados: number, total: number): string[] {
    const quedan = total - pasados;
    const hechos = [`Pasamos ${pasados} de ${total}.`];
    if (quedan > 0) hechos.push(`${quedan === 1 ? "1 no se pudo pasar. Sigue" : `${quedan} no se pudieron pasar. Siguen`} a nombre de ${nombre}.`);
    return hechos;
  }

  async function pasar() {
    if (ocupado.current || datos === null) return;
    ocupado.current = true;
    setPasando(true);
    setResultado(null);
    const antes = lista;
    const envio = await pasarEnTandas(profesionalId, asignaciones);
    const conTope = new Set(envio.noPasados.filter((n) => n.motivo === "tope_diario_de_traspasos").map((n) => n.turno_id));
    const avisos: string[] = [];
    const nombres = sinAviso(envio.pasados, antes);
    if (nombres.length > 0) {
      const cuantos = nombres.length === 1 ? "1 cliente no recibe el aviso: avisale vos." : `${nombres.length} clientes no reciben el aviso: avisales vos.`;
      avisos.push(`${cuantos} ${nombres.join(", ")}.`);
    }
    if (envio.pasados.some((p) => p.calendario.estado === "error" || p.calendario_anterior === "error")) {
      avisos.push(avisoDeResultado({ calendario: { estado: "error" } }) ?? "");
    }
    const incierto = envio.corte !== null && quedoSinSaber(envio.corte.error);
    if (envio.corte !== null && !incierto) avisos.push(textoError(envio.corte.error));

    const terminar = (pasados: number) => {
      setPasando(false);
      setPreguntando(false);
      ocupado.current = false;
      mostrar({ hechos: contar(datos.nombre, pasados, antes.length), deEnvio: true, avisos, conTope });
    };
    if (incierto) {
      setPasando(false);
      setPreguntando(false);
      ocupado.current = false;
      let despues: Datos | null = null;
      duda.preguntar(
        envio.corte?.error,
        async () => {
          despues = await releer();
        },
        () => {
          // De la tanda que quedó sin respuesta no se sabe a quién le llegó el aviso.
          avisos.push("Puede haber clientes sin avisar.");
          if (despues === null) {
            recargar();
            mostrar({ hechos: [], deEnvio: true, avisos, conTope });
            return;
          }
          const siguen = new Set(despues.turnos.map((t) => t.id));
          terminar(asignaciones.filter((a) => !siguen.has(a.turno_id)).length);
        },
      );
      return;
    }
    try {
      await releer();
    } catch {
      // Lo que se pasó ya se sabe; la lista se vuelve a pedir y, si no se puede, se dice.
      setDatos(null);
      recargar();
    }
    terminar(envio.pasados.length);
  }

  async function quitar(turno: TurnoFuturo): Promise<string | null> {
    const pendiente = turno.status === "pending";
    let r;
    try {
      r = pendiente ? await rechazarTurno(turno.id, motivo) : await cancelarTurno(turno.id);
    } catch (e) {
      const verComoQuedo = () => setEnfocar((n) => n + 1);
      if (!duda.preguntar(e, releer, verComoQuedo)) return textoError(e);
      setQuitando(null);
      return null;
    }
    try {
      await releer();
    } catch {
      setDatos(null);
      recargar();
    }
    setQuitando(null);
    const aviso = avisoDeResultado(r);
    mostrar({ hechos: [pendiente ? "Turno rechazado." : "Cancelado. El horario quedó libre."], deEnvio: false, avisos: aviso === null ? [] : [aviso], conTope: SIN_TOPE });
    return null;
  }

  function fila(t: TurnoFuturo) {
    const id = `turno-${t.id}`;
    const cliente = t.customer_name ?? "Sin nombre";
    const puedeAlguien = t.pueden_tomarlo.length > 0;
    return (
      <li key={t.id} className="traspaso-fila" role="group" aria-labelledby={`${id}-cuando ${id}-quien`}>
        <p id={`${id}-cuando`} className="traspaso-cuando">
          {agrupado ? horaDe(t.start_at) : diaMesYHora(t.start_at)}
          {agrupado && <span className="ui-solo-lectores"> del {diaLargo(diaDe(t.start_at))}</span>}
        </p>
        <p id={`${id}-quien`}>
          {cliente} · {t.service_name}
        </p>
        {resultado?.conTope.has(t.id) && <p className="traspaso-motivo">{TOPE_DIARIO}</p>}
        {puedeAlguien ? (
          <label className="traspaso-a">
            <strong>Pasar a</strong>
            <select
              className="ui-control"
              value={t.pueden_tomarlo.some((p) => p.id === elegidos[t.id]) ? elegidos[t.id] : ""}
              disabled={pasando}
              onChange={(e) => {
                const valor = e.target.value;
                setElegidos((antes) => ({ ...antes, [t.id]: valor }));
              }}
            >
              <option value="">Elegí a quién</option>
              {t.pueden_tomarlo.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <>
            <p className="traspaso-nadie">Nadie está libre</p>
            <Boton
              variante="enlace"
              className="traspaso-quitar"
              disabled={pasando}
              onClick={() => {
                setMotivo("");
                setQuitando(t);
              }}
            >
              {t.status === "pending" ? "Rechazar turno" : "Cancelar turno"}
            </Boton>
          </>
        )}
      </li>
    );
  }

  const porDia = new Map<string, TurnoFuturo[]>();
  for (const t of lista) {
    const dia = agrupado ? diaDe(t.start_at) : "";
    porDia.set(dia, [...(porDia.get(dia) ?? []), t]);
  }
  const noCarga = datos === null && carga.estado === "error";
  const pregunta = lista.length === 1 ? "¿Pasar el turno?" : `¿Pasar ${cuantosTurnos(asignaciones.length)}?`;

  return (
    <FormularioDeSeccion seccion="Profesionales" titulo={datos ? `Turnos de ${datos.nombre}` : "Turnos sin resolver"} alVolver={() => void navegar("/profesionales")}>
      <AvisoDeCambios hayCambios={asignaciones.length > 0} />
      <div className="traspaso">
        {!enLinea && (
          <p className="bajas-aviso" role="alert">
            {SIN_CONEXION}
          </p>
        )}
        {datos === null && carga.estado !== "error" && <EstadoCargando mensaje="Buscando quién está libre…" />}
        {noCarga &&
          (carga.sinPermiso ? <SinPermiso /> : <EstadoError mensaje="No pudimos cargar los turnos." alReintentar={recargar} />)}
        {datos !== null && lista.length > 0 && <p className="traspaso-cuantos">{cuantosTurnos(lista.length)} sin resolver</p>}
        <div ref={cajaDeResultado} tabIndex={-1} role="status" className="traspaso-resultado">
          {resultado !== null &&
            !(resultado.deEnvio && datos !== null && lista.length === 0) &&
            resultado.hechos.map((texto, i) => (
              <p key={texto} className={clases(i === 0 ? "bajas-hecho" : "bajas-aviso")}>
                {texto}
              </p>
            ))}
          {resultado?.avisos.map((texto) => (
            <p key={texto} className="bajas-aviso">
              {texto}
            </p>
          ))}
          {datos !== null && lista.length === 0 && (
            <p>
              {resultado !== null && "Listo. "}No queda ningún turno de {datos.nombre}.
            </p>
          )}
        </div>
        {datos !== null && lista.length === 0 && (
          <Boton onClick={() => void navegar("/profesionales")}>Volver a Profesionales</Boton>
        )}
        {datos !== null && nadie && <p className="bajas-aviso">Nadie está libre para estos turnos. Podés cancelarlos.</p>}

        {datos !== null && varios && personas.length > 0 && (
          <div className="traspaso-todos" role="group" aria-labelledby={idTodos}>
            <h2 id={idTodos}>Pasar todos a</h2>
            <div className="traspaso-pastillas">
              {personas.map((p) => (
                <Chip
                  key={p.id}
                  disabled={pasando}
                  seleccionado={lista.every((t) => !t.pueden_tomarlo.some((x) => x.id === p.id) || elegidos[t.id] === p.id)}
                  onClick={() =>
                    setElegidos((antes) => ({
                      ...antes,
                      ...Object.fromEntries(lista.filter((t) => t.pueden_tomarlo.some((x) => x.id === p.id)).map((t) => [t.id, p.id])),
                    }))
                  }
                >
                  {p.name} · {p.puede} de {lista.length}
                </Chip>
              ))}
            </div>
            <p className="bajas-nota">Los que no puede hacer quedan abajo.</p>
          </div>
        )}

        {[...porDia].map(([dia, delDia]) => (
          <div key={dia || "todos"}>
            {dia !== "" && <h2 className="traspaso-dia">{diaLargo(dia)}</h2>}
            <ul className="traspaso-lista">{delDia.map(fila)}</ul>
          </div>
        ))}

        {datos !== null && personas.length > 0 && (
          <div className="traspaso-pie">
            <Boton disabled={asignaciones.length === 0 || pasando || !enLinea} onClick={() => setPreguntando(true)}>
              {pasando ? "Pasando…" : varios ? `Pasar ${cuantosTurnos(asignaciones.length)}` : "Pasar el turno"}
            </Boton>
          </div>
        )}
      </div>

      {preguntando && (
        <Hoja titulo={pregunta} textoCerrar="Volver" bloqueada={pasando} alCerrar={() => setPreguntando(false)}>
          <div className="bajas-hoja">
            <p>Se mantienen día, hora y servicio. Le avisamos a cada cliente.</p>
            {!enLinea && <p role="alert">{SIN_CONEXION}</p>}
            <Boton disabled={pasando || !enLinea} onClick={() => void pasar()}>
              {pasando ? "Pasando…" : "Sí, pasar y avisar"}
            </Boton>
          </div>
        </Hoja>
      )}
      {quitando && (
        <HojaDeConfirmacion
          titulo={`¿${quitando.status === "pending" ? "Rechazar" : "Cancelar"} el turno de ${quitando.customer_name?.trim().split(/\s+/)[0] ?? "este cliente"}?`}
          texto={quitando.cambio_pendiente ? "Se le avisa al cliente. También se cierra el pedido de cambio." : "Se le avisa al cliente."}
          confirmar={quitando.status === "pending" ? "Sí, rechazar" : "Sí, cancelar"}
          alConfirmar={() => quitar(quitando)}
          alCerrar={() => setQuitando(null)}
        >
          {quitando.status === "pending" && (
            <>
              <label className="turno-motivo">
                Motivo (opcional)
                <textarea rows={2} maxLength={200} value={motivo} onChange={(e) => setMotivo(e.target.value)} />
              </label>
              <p className="bajas-nota">El cliente lo puede ver en Mis turnos.</p>
            </>
          )}
        </HojaDeConfirmacion>
      )}
      {duda.hoja}
    </FormularioDeSeccion>
  );
}
