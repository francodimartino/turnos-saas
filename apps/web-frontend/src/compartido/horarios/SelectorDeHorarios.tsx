import { useEffect, useId, useMemo, useRef, useState } from "react";
import { diaCorto, diasEntre, fechaEnZona, fechaLarga, horaEnZona, instanteDe, mesCorto, numeroDeDia, sumarDias } from "./fechas";
import type { EstadoDeHorarios, Horario, MasFechas } from "./tipos";
import "./horarios.css";

interface Props {
  estado: EstadoDeHorarios;
  zonaHoraria: string;
  /** Inicio del horario elegido (el de `Horario.inicio`), o `null`. */
  elegido: string | null;
  onElegir: (horario: Horario) => void;
  onReintentar: () => void;
  /** Pide las fechas siguientes; sin esto no se ofrece "Ver más fechas". */
  onVerMas?: () => void;
  /** Nivel del título "Horarios del ..." (3 por defecto; más hondo si el selector va dentro de otra sección). */
  nivelDeTitulo?: 3 | 5;
}

const FRANJAS = [
  { nombre: "Mañana", hasta: 12 },
  { nombre: "Tarde", hasta: 20 },
  { nombre: "Noche", hasta: 24 },
] as const;

interface HorarioConHora {
  horario: Horario;
  hora: string;
  instante: number;
}

/**
 * Día y hora de un turno: una tira de días (de hoy hacia adelante) y los horarios libres del día elegido, en la zona
 * horaria del negocio. No sabe de dónde vienen los horarios: quien lo usa le pasa el estado de la consulta.
 */
export function SelectorDeHorarios({ estado, zonaHoraria, elegido, onElegir, onReintentar, onVerMas, nivelDeTitulo = 3 }: Props) {
  if (estado.tipo === "cargando") return <Esqueleto />;
  if (estado.tipo === "error") {
    return (
      <div className="horarios-error">
        <p role="alert">{estado.mensaje}</p>
        <button type="button" className="boton" onClick={onReintentar}>
          Reintentar
        </button>
      </div>
    );
  }
  return <Calendario estado={estado} zonaHoraria={zonaHoraria} elegido={elegido} onElegir={onElegir} onReintentar={onReintentar} onVerMas={onVerMas} nivelDeTitulo={nivelDeTitulo} />;
}

function Esqueleto() {
  return (
    <div className="horarios-esqueleto" role="status">
      <span className="solo-lectores">Buscando horarios…</span>
      <div className="esqueleto-dias" aria-hidden="true">
        {Array.from({ length: 7 }, (_, i) => (
          <span key={i} className="esqueleto" />
        ))}
      </div>
      <div className="esqueleto-horas" aria-hidden="true">
        {Array.from({ length: 6 }, (_, i) => (
          <span key={i} className="esqueleto" />
        ))}
      </div>
    </div>
  );
}

function Calendario({
  estado,
  zonaHoraria,
  elegido,
  onElegir,
  onReintentar,
  onVerMas,
  nivelDeTitulo = 3,
}: Props & { estado: Extract<EstadoDeHorarios, { tipo: "listo" }> }) {
  const idGrupo = useId();
  const Titulo = nivelDeTitulo === 3 ? "h3" : "h5";
  const [fechaElegida, setFechaElegida] = useState<string | null>(null);

  const { dias, porDia } = useMemo(() => {
    const mapa = new Map<string, HorarioConHora[]>();
    for (const horario of estado.horarios) {
      const instante = instanteDe(horario.inicio);
      if (instante === null) continue;
      const fecha = fechaEnZona(instante, zonaHoraria);
      const lista = mapa.get(fecha) ?? [];
      lista.push({ horario, hora: horaEnZona(instante, zonaHoraria), instante: instante.getTime() });
      mapa.set(fecha, lista);
    }
    return { dias: Array.from({ length: estado.dias }, (_, i) => sumarDias(estado.hoy, i)), porDia: mapa };
  }, [estado, zonaHoraria]);

  const primerDiaConHorarios = dias.find((d) => porDia.has(d)) ?? null;
  const fecha = fechaElegida ?? primerDiaConHorarios;
  const delDia = fecha === null ? [] : (porDia.get(fecha) ?? []);
  const siguienteConHorarios = fecha === null ? null : (dias.find((d) => d > fecha && porDia.has(d)) ?? null);

  // La tira se desplaza hasta el día mostrado (el primero con horarios puede estar fuera de la pantalla).
  const tira = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const marcado = tira.current?.querySelector<HTMLElement>("input:checked");
    marcado?.closest("label")?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [fecha]);

  if (primerDiaConHorarios === null) {
    return (
      <div className="horarios-vacio">
        {estado.aviso !== null && <Aviso texto={estado.aviso} onReintentar={onReintentar} />}
        <p>
          {estado.masFechas?.hayMas === true
            ? `No hay horarios libres en los próximos ${estado.dias} días.`
            : `No hay horarios libres en los próximos ${estado.dias} días. Volvé a mirar más adelante.`}
        </p>
        <VerMasFechas masFechas={estado.masFechas} hoy={estado.hoy} onVerMas={onVerMas} />
      </div>
    );
  }

  return (
    <div className="horarios">
      {estado.aviso !== null && <Aviso texto={estado.aviso} onReintentar={onReintentar} />}
      <fieldset className="grupo-opciones">
        <legend className="subtitulo">Día</legend>
        <div className="tira-de-dias" ref={tira}>
          {dias.map((d) => {
            const hay = porDia.has(d);
            return (
              <label key={d} className={`dia${hay ? "" : " dia-sin-horarios"}`}>
                <input
                  type="radio"
                  name={`${idGrupo}-dia`}
                  checked={d === fecha}
                  onChange={() => setFechaElegida(d)}
                  aria-label={`${fechaLarga(d)}${hay ? "" : ", sin horarios"}`}
                />
                <span className="dia-caja" aria-hidden="true">
                  <span className="dia-semana">{diaCorto(d)}</span>
                  <span className="dia-numero">{numeroDeDia(d)}</span>
                  <span className="dia-mes">{mesCorto(d)}</span>
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>
      <VerMasFechas masFechas={estado.masFechas} hoy={estado.hoy} onVerMas={onVerMas} />
      {fecha !== null && (
        <div className="horas-del-dia" aria-live="polite">
          <Titulo className="subtitulo">Horarios del {fechaLarga(fecha)}</Titulo>
          {delDia.length === 0 ? (
            <div className="horarios-vacio">
              <p>No hay horarios libres ese día.</p>
              {siguienteConHorarios !== null && (
                <button type="button" className="boton boton-secundario" onClick={() => setFechaElegida(siguienteConHorarios)}>
                  Ver el {fechaLarga(siguienteConHorarios)}
                </button>
              )}
            </div>
          ) : (
            <Horas idGrupo={idGrupo} delDia={delDia} elegido={elegido} onElegir={onElegir} />
          )}
        </div>
      )}
    </div>
  );
}

/**
 * "Ver más fechas": pide la ventana siguiente. Mientras carga el botón queda con `aria-disabled` (no `disabled`, para no
 * perder el foco) y los clics no hacen nada; al llegar al último día reservable se reemplaza por un aviso y el foco pasa a él.
 */
function VerMasFechas({ masFechas, hoy, onVerMas }: { masFechas: MasFechas | undefined; hoy: string; onVerMas: (() => void) | undefined }) {
  const finRef = useRef<HTMLParagraphElement>(null);
  const teniaFoco = useRef(false);
  const hayMas = masFechas?.hayMas === true && onVerMas !== undefined;
  useEffect(() => {
    if (!hayMas && teniaFoco.current) {
      teniaFoco.current = false;
      finRef.current?.focus();
    }
  }, [hayMas]);
  if (masFechas === undefined) return null;
  if (!hayMas) {
    if (masFechas.ultimaFecha === null) return null;
    // Los días de anticipación máxima son los del negocio: salen de la fecha límite que informa el servidor.
    const diasLimite = diasEntre(hoy, masFechas.ultimaFecha);
    return (
      <p ref={finRef} tabIndex={-1} className="mas-fechas-fin" role="status">
        Ya ves todas las fechas disponibles: este negocio recibe reservas hasta {diasLimite} {diasLimite === 1 ? "día" : "días"} adelante y el
        último día para reservar es el {fechaLarga(masFechas.ultimaFecha)}.
      </p>
    );
  }
  return (
    <div className="mas-fechas">
      <button
        type="button"
        className="boton boton-secundario"
        aria-disabled={masFechas.cargando}
        onClick={() => {
          if (masFechas.cargando) return;
          teniaFoco.current = true;
          onVerMas?.();
        }}
      >
        Ver más fechas
      </button>
      {masFechas.cargando && <p role="status">Buscando más fechas…</p>}
      {masFechas.error !== null && <p role="alert">{masFechas.error}</p>}
    </div>
  );
}

function Horas({
  idGrupo,
  delDia,
  elegido,
  onElegir,
}: {
  idGrupo: string;
  delDia: readonly HorarioConHora[];
  elegido: string | null;
  onElegir: (h: Horario) => void;
}) {
  const instanteElegido = elegido === null ? null : (instanteDe(elegido)?.getTime() ?? null);
  return (
    <>
      {FRANJAS.map((franja, i) => {
        const desde = FRANJAS[i - 1]?.hasta ?? 0;
        const horas = delDia.filter((h) => Number(h.hora.slice(0, 2)) >= desde && Number(h.hora.slice(0, 2)) < franja.hasta);
        if (horas.length === 0) return null;
        return (
          <fieldset key={franja.nombre} className="grupo-opciones">
            <legend className="franja">{franja.nombre}</legend>
            <div className="horas">
              {horas.map(({ horario, hora, instante }) => (
                <label key={horario.inicio} className="hora">
                  <input
                    type="radio"
                    name={`${idGrupo}-hora`}
                    checked={instante === instanteElegido}
                    onChange={() => onElegir(horario)}
                  />
                  <span className="hora-caja">{hora}</span>
                </label>
              ))}
            </div>
          </fieldset>
        );
      })}
    </>
  );
}

function Aviso({ texto, onReintentar }: { texto: string; onReintentar: () => void }) {
  return (
    <div className="aviso aviso-horarios" role="alert">
      <p>{texto}</p>
      <button type="button" className="boton boton-secundario" onClick={onReintentar}>
        Reintentar
      </button>
    </div>
  );
}
