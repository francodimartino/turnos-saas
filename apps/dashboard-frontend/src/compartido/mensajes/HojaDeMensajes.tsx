import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import { TrasUnMomento } from "../TrasUnMomento";
import { borradoresDeHueco, borradorDeRecordatorio, borradorDeRecuperacion, confirmarEnvio, leerHoy } from "../../api/hoy";
import type { Borrador, Hueco, PedidoDeEnvio, TareaDeHoy } from "../../api/tiposDeHoy";
import { AvisoDeCambios, HojaDePregunta } from "../AvisoDeCambios";
import { erroresDeApi } from "../errores";
import { NoSabemosSiSeGuardo } from "../NoSabemosSiSeGuardo";
import { abrirWhatsapp } from "../navegacion";
import { horaDe } from "../turnos/fechas";
import { Boton } from "../ui/Boton";
import { EstadoCargando } from "../ui/Estados";
import { Hoja } from "../ui/Hoja";
import "./mensajes.css";

export type TareaConMensajes = Exclude<TareaDeHoy, { tipo: "aprobar" | "sin_atencion" }>;

interface Persona {
  /** El turno (recordatorios) o la ficha: es la clave de todo lo que se dice de esa persona. */
  clave: string;
  nombre: string;
  detalle?: string;
}

interface Fallo {
  mensaje: string;
  reintentable: boolean;
}

const TITULOS = { hueco: "Avisarles", confirmar: "Recordarles", recuperar: "Escribirle" } as const;
/** La clave del pedido de borradores del hueco, que es uno solo para toda la lista. */
const TODO_EL_HUECO = "hueco";

/** No se sabe si el servidor llegó a hacerlo. */
const incierto = (e: unknown) => !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500 || e.codigo === "pedido_en_curso";

function falloDe(e: unknown): Fallo {
  const reintentable = incierto(e) || (e instanceof ErrorApi && e.estado === 429);
  return { mensaje: erroresDeApi(e).general ?? "No se pudo completar la operación", reintentable };
}

function destinatariosDe(tarea: TareaConMensajes): (Persona & { enviado: boolean })[] {
  if (tarea.tipo === "confirmar") {
    return tarea.destinatarios.map((d) => ({
      clave: d.booking_id,
      nombre: d.customer_name,
      detalle: `${d.service_name} con ${d.professional_name} · ${horaDe(d.start_at)}`,
      enviado: d.enviado,
    }));
  }
  return tarea.destinatarios.map((d) => ({ clave: d.end_customer_id, nombre: d.customer_name, enviado: d.enviado }));
}

interface Props {
  tarea: TareaConMensajes;
  /** El hueco del que se avisa (solo en esa tarea). */
  hueco: Hueco | null;
  alCerrar: () => void;
  /** Se registró un envío, o lo que se mostraba quedó viejo: hay que volver a pedir los datos. */
  alCambiar: () => void;
  /** Título de la hoja, si quien la abre lo nombra distinto. */
  titulo?: string;
  /** Se registró el envío a esa persona; `quedan` es a cuántas más se les puede escribir, con las de las tandas que siguen. */
  alEnviar?: (clave: string, quedan: number) => void;
}

/**
 * La hoja de los mensajes de una tarea, uno por persona: el texto se puede editar, "Abrir WhatsApp" abre el chat y
 * en su lugar queda "¿Lo enviaste?". Solo "Sí, lo envié" registra el envío; "Todavía no" no registra nada.
 */
export function HojaDeMensajes({ tarea: actualizada, hueco: huecoActual, alCerrar, alCambiar, titulo, alEnviar }: Props) {
  // Lo que había al abrir: una recarga de Hoy no cambia la lista mientras se la recorre.
  const [tarea] = useState(actualizada);
  const [hueco] = useState(huecoActual);
  const [destinatarios] = useState(() => destinatariosDe(tarea));
  const [borradores, setBorradores] = useState<Readonly<Record<string, Borrador>>>({});
  const [sinTelefono, setSinTelefono] = useState<Persona[] | null>(null);
  const [restantes, setRestantes] = useState(0);
  const [fallos, setFallos] = useState<Readonly<Record<string, Fallo | null>>>({});
  const [textos, setTextos] = useState<Readonly<Record<string, string>>>({});
  const [preguntando, setPreguntando] = useState<Readonly<Record<string, boolean>>>({});
  const [fallosDeEnvio, setFallosDeEnvio] = useState<Readonly<Record<string, string | null>>>({});
  const [enviados, setEnviados] = useState<ReadonlySet<string>>(() => new Set(destinatarios.filter((d) => d.enviado).map((d) => d.clave)));
  const [elegida, setElegida] = useState<string | null>(null);
  const [enviando, setEnviando] = useState<string | null>(null);
  const [recienEnviado, setRecienEnviado] = useState<string | null>(null);
  const [descartando, setDescartando] = useState(false);
  // A quién se le anotaba el envío cuando se cortó.
  const [sinSaber, setSinSaber] = useState<string | null>(null);
  const pedidos = useRef(new Set<string>());
  const tomado = useRef(false);
  const botonAbrir = useRef<HTMLButtonElement>(null);
  const pregunta = useRef<HTMLParagraphElement>(null);
  const botonSi = useRef<HTMLButtonElement>(null);
  const final = useRef<HTMLParagraphElement>(null);
  // Tras un envío o un "Todavía no", el foco va a "Abrir WhatsApp" en cuanto esté (el borrador puede estar en camino).
  const irAAbrir = useRef(false);
  const idPregunta = useId();
  const idTexto = useId();

  // En el hueco, quienes le sirve el espacio los decide el servidor al armar los borradores.
  const personas: Persona[] =
    tarea.tipo === "hueco" && sinTelefono !== null
      ? [
          ...destinatarios.filter((d) => d.enviado || borradores[d.clave] !== undefined || sinTelefono.some((s) => s.clave === d.clave)),
          ...Object.values(borradores)
            .filter((b) => !destinatarios.some((d) => d.clave === b.end_customer_id))
            .map((b) => ({ clave: b.end_customer_id, nombre: b.customer_name ?? "Sin nombre" })),
          ...sinTelefono.filter((s) => !destinatarios.some((d) => d.clave === s.clave)),
        ]
      : destinatarios;
  const escribible = (clave: string) => !enviados.has(clave) && !sinTelefono?.some((s) => s.clave === clave);
  const actual = personas.find((p) => p.clave === elegida && escribible(p.clave)) ?? personas.find((p) => escribible(p.clave));
  const claveDePedido = tarea.tipo === "hueco" ? TODO_EL_HUECO : actual?.clave;
  const borrador = actual ? borradores[actual.clave] : undefined;
  const faltaPedir = tarea.tipo === "hueco" ? sinTelefono === null : actual !== undefined && borrador === undefined;
  const fallo = claveDePedido === undefined ? null : (fallos[claveDePedido] ?? null);

  const pedir = useCallback(
    (clave: string) => {
      if (pedidos.current.has(clave)) return;
      pedidos.current.add(clave);
      const pedido =
        tarea.tipo === "hueco"
          ? borradoresDeHueco(hueco!).then((r) => {
              setBorradores(Object.fromEntries(r.borradores.map((b) => [b.end_customer_id, b])));
              setRestantes(r.restantes);
              setSinTelefono(r.sin_telefono.map((s) => ({ clave: s.end_customer_id, nombre: s.customer_name ?? "Sin nombre" })));
            })
          : (tarea.tipo === "confirmar" ? borradorDeRecordatorio(clave) : borradorDeRecuperacion(clave)).then((b) => {
              setBorradores((antes) => ({ ...antes, [clave]: b }));
            });
      void pedido
        .catch((e: unknown) => {
          const nuevo = falloDe(e);
          setFallos((f) => ({ ...f, [clave]: nuevo }));
          // Un rechazo (se ocupó el hueco, el turno ya no está vigente) dice que lo que se ve quedó viejo.
          if (!nuevo.reintentable) alCambiar();
        })
        .finally(() => pedidos.current.delete(clave));
    },
    [tarea, hueco, alCambiar],
  );

  useEffect(() => {
    if (faltaPedir && claveDePedido !== undefined && fallos[claveDePedido] === undefined) pedir(claveDePedido);
  }, [faltaPedir, claveDePedido, fallos, pedir]);

  const preguntada = actual ? (preguntando[actual.clave] ?? false) : false;
  const errorDeEnvio = actual ? (fallosDeEnvio[actual.clave] ?? null) : null;
  // La pregunta aparece al volver de WhatsApp: el foco va a ella, no al "Sí".
  useEffect(() => {
    if (preguntada) pregunta.current?.focus();
  }, [preguntada]);
  useEffect(() => {
    if (errorDeEnvio !== null && enviando === null) botonSi.current?.focus();
  }, [errorDeEnvio, enviando]);

  const yaEnviados = personas.filter((p) => enviados.has(p.clave)).length;
  // A quien no tiene teléfono no se le puede escribir: no entra en la cuenta.
  const total = personas.filter((p) => enviados.has(p.clave) || escribible(p.clave)).length;
  const terminado = !faltaPedir && !actual && yaEnviados > 0;

  useEffect(() => {
    const boton = botonAbrir.current;
    if (!irAAbrir.current || !boton || boton.disabled) return;
    irAAbrir.current = false;
    // Si mientras tanto la persona fue a otro control, se queda donde está.
    const enfocado = document.activeElement;
    if (enfocado === document.body || enfocado?.matches(".ui-hoja")) boton.focus();
  });
  useEffect(() => {
    if (terminado && recienEnviado !== null) final.current?.focus();
  }, [terminado, recienEnviado]);

  const texto = actual && borrador ? (textos[actual.clave] ?? borrador.texto) : "";
  const hayCambios = Object.entries(textos).some(([clave, t]) => escribible(clave) && t !== borradores[clave]?.texto);

  function cerrar() {
    if (hayCambios) setDescartando(true);
    else alCerrar();
  }

  async function siLoEnvie(persona: Persona, b: Borrador) {
    if (tomado.current) return;
    tomado.current = true;
    const { clave } = persona;
    const pedido: PedidoDeEnvio =
      tarea.tipo === "confirmar"
        ? { tipo: "recordatorio", booking_id: clave }
        : tarea.tipo === "hueco"
          ? { tipo: "aviso_hueco", aviso_hueco_id: b.aviso_hueco_id! }
          : { tipo: "recuperacion", end_customer_id: clave };
    setEnviando(clave);
    setRecienEnviado(null);
    setFallosDeEnvio((f) => ({ ...f, [clave]: null }));
    try {
      await confirmarEnvio(pedido);
      setEnviados((antes) => new Set(antes).add(clave));
      setRecienEnviado(persona.nombre);
      irAAbrir.current = true;
      setElegida(null);
      alEnviar?.(clave, personas.filter((p) => p.clave !== clave && escribible(p.clave)).length + restantes);
      alCambiar();
    } catch (e) {
      // Pudo haberse anotado: se saca la pregunta, que ofrecería repetirlo.
      if (incierto(e)) {
        setPreguntando((p) => ({ ...p, [clave]: false }));
        setSinSaber(clave);
      } else {
        setFallosDeEnvio((f) => ({ ...f, [clave]: falloDe(e).mensaje }));
        alCambiar();
      }
    } finally {
      tomado.current = false;
      setEnviando(null);
    }
  }

  const ocupado = enviando !== null;

  /** Lo que quedó anotado se ve en la pantalla de abajo: la hoja se cierra, salvo que haya otros textos a medias. */
  function verComoQuedo(clave: string) {
    setSinSaber(null);
    alCambiar();
    const otros = Object.entries(textos).some(([k, t]) => k !== clave && escribible(k) && t !== borradores[k]?.texto);
    if (otros) setDescartando(true);
    else alCerrar();
  }

  return (
    <Hoja titulo={titulo ?? TITULOS[tarea.tipo]} alCerrar={cerrar} bloqueada={ocupado}>
      <AvisoDeCambios hayCambios={hayCambios} />
      <p className="ui-solo-lectores" role="status">
        {recienEnviado && `Enviado a ${recienEnviado}.`}
      </p>
      {!(tarea.tipo === "hueco" && sinTelefono === null) && total > 0 && (
        <p className="mensajes-cuenta">
          {yaEnviados} de {total} enviados
        </p>
      )}
      <ul className="mensajes-personas">
        {personas.map((p) => (
          <li key={p.clave}>
            <button
              type="button"
              className="mensajes-persona"
              aria-current={p.clave === actual?.clave ? "true" : undefined}
              disabled={ocupado || !escribible(p.clave)}
              onClick={() => setElegida(p.clave)}
            >
              <span className="mensajes-persona-nombre">{p.nombre}</span>
              {p.detalle && <span className="mensajes-persona-detalle">{p.detalle}</span>}
              {enviados.has(p.clave) ? (
                <span className="mensajes-persona-estado mensajes-enviado">
                  <span aria-hidden="true">✓ </span>Enviado
                </span>
              ) : (
                !escribible(p.clave) && <span className="mensajes-persona-estado">Sin teléfono</span>
              )}
            </button>
          </li>
        ))}
      </ul>
      {restantes > 0 && (
        <p>
          {restantes === 1 ? "Queda 1 persona más en espera." : `Quedan ${restantes} personas más en espera.`} Cuando mandes estos avisos, volvé a
          abrirlos para preparar los siguientes.
        </p>
      )}
      {faltaPedir && !fallo && (
        <TrasUnMomento>
          <EstadoCargando />
        </TrasUnMomento>
      )}
      {faltaPedir && fallo && (
        <div className="mensajes-fallo">
          <p role="alert">{fallo.mensaje}</p>
          {fallo.reintentable && claveDePedido !== undefined && (
            <Boton
              variante="contorno"
              onClick={() => {
                setFallos((f) => ({ ...f, [claveDePedido]: null }));
                pedir(claveDePedido);
              }}
            >
              Reintentar
            </Boton>
          )}
        </div>
      )}
      {!faltaPedir && !actual && restantes === 0 && (
        <p ref={final} className="mensajes-final" tabIndex={-1}>
          {terminado ? "Listo, marcaste todos como enviados." : "No hay a quién escribirle por WhatsApp."}
        </p>
      )}
      {actual && borrador && (
        <div className="mensajes-texto" key={actual.clave}>
          <label htmlFor={idTexto}>Mensaje para {actual.nombre}</label>
          <textarea
            id={idTexto}
            rows={6}
            value={texto}
            disabled={ocupado}
            onChange={(e) => setTextos((t) => ({ ...t, [actual.clave]: e.target.value }))}
          />
          {preguntada ? (
            <div className="mensajes-pregunta" role="group" aria-labelledby={idPregunta}>
              <p id={idPregunta} ref={pregunta} tabIndex={-1}>
                ¿Lo enviaste?
              </p>
              <Boton ref={botonSi} disabled={ocupado} onClick={() => void siLoEnvie(actual, borrador)}>
                {ocupado ? "Guardando…" : "Sí, lo envié"}
              </Boton>
              <Boton
                variante="contorno"
                disabled={ocupado}
                onClick={() => {
                  irAAbrir.current = true;
                  setPreguntando((p) => ({ ...p, [actual.clave]: false }));
                  setFallosDeEnvio((f) => ({ ...f, [actual.clave]: null }));
                }}
              >
                Todavía no
              </Boton>
            </div>
          ) : texto.trim() === "" ? (
            <p role="alert">Escribí el mensaje.</p>
          ) : (
            <Boton
              ref={botonAbrir}
              disabled={ocupado}
              onClick={() => {
                abrirWhatsapp(borrador.customer_phone, texto);
                setPreguntando((p) => ({ ...p, [actual.clave]: true }));
              }}
            >
              Abrir WhatsApp
            </Boton>
          )}
          {errorDeEnvio && <p role="alert">{errorDeEnvio}</p>}
        </div>
      )}
      {sinSaber !== null && <NoSabemosSiSeGuardo alVer={leerHoy} alVisto={() => verComoQuedo(sinSaber)} />}
      {descartando && <HojaDePregunta seguir={() => setDescartando(false)} salir={alCerrar} />}
    </Hoja>
  );
}
