import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { diaCorto, fechaEnZona, horaEnZona, instanteDe, zonaValida } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { formatearDuracion, formatearPrecio } from "./formatos";
import { DATOS_VACIOS, type DatosDelFormulario } from "./reserva/datos";
import { AlmacenDeIntento } from "./reserva/intento";
import { FlujoDeReserva } from "./reserva/FlujoDeReserva";
import { ResumenDelTurno } from "./ResumenDelTurno";
import { HorariosDelServicio } from "./HorariosDelServicio";
import { OpcionRadio } from "./OpcionRadio";
import { PasoDeReserva } from "./PasoDeReserva";
import { Boton } from "../../compartido/ui/Boton";
import { Tarjeta } from "../../compartido/ui/Tarjeta";

/** `"cualquiera"` pide los horarios de todo el equipo del servicio. */
const CUALQUIERA = "cualquiera";

interface Elecciones {
  servicioId: string | null;
  /** Id del profesional o `CUALQUIERA`. */
  profesionalId: string | null;
  horario: Horario | null;
}

type Servicio = Negocio["servicios"][number];

/** Los pasos que, una vez elegidos, se colapsan y se pueden volver a abrir. */
type PasoColapsable = "servicio" | "profesional";

/** "mié 30/12 · 11:00": el resumen corto de la barra del celular. */
function momentoCorto(inicio: string, zona: string): string | null {
  const instante = instanteDe(inicio);
  if (instante === null) return null;
  const fecha = fechaEnZona(instante, zona);
  const [, mes, dia] = fecha.split("-").map(Number);
  return `${diaCorto(fecha)} ${dia}/${mes} · ${horaEnZona(instante, zona)}`;
}

/** Mensaje cuando el horario elegido dejó de estar libre al volver a consultar. */
export const AVISO_HORARIO_OCUPADO = "El horario que habías elegido ya no está libre. Elegí otro.";

/** Servicio, profesional y día y hora de un turno, en ese orden: cada paso se habilita cuando están los anteriores. */
export function PasosDeReserva({ negocio }: { negocio: Negocio }) {
  const idBase = useId();
  // Un paso elegido queda abierto mientras se lo está cambiando.
  const [editando, setEditando] = useState<PasoColapsable | null>(null);
  const [enfocar, setEnfocar] = useState<{ paso: PasoColapsable | "horario" } | null>(null);
  const seccionServicio = useRef<HTMLElement>(null);
  const seccionProfesional = useRef<HTMLElement>(null);
  const seccionHorario = useRef<HTMLElement>(null);
  // Solo un toque o un clic colapsa el paso: con el teclado, elegir no cambia la pantalla bajo el foco (las flechas eligen).
  const conPuntero = useRef(false);
  const zona = zonaValida(negocio.zona_horaria);
  const [elecciones, setElecciones] = useState<Elecciones>({ servicioId: null, profesionalId: null, horario: null });

  const horarioElegido = useRef<Horario | null>(null);
  const [avisoHorario, setAvisoHorario] = useState<string | null>(null);
  // La clave del intento de reserva sobrevive a volver a elegir el horario: un reintento tras un corte no duplica el turno.
  const [intento] = useState(() => new AlmacenDeIntento());
  const [reservando, setReservando] = useState(false);
  // Lo escrito en el formulario vive solo acá, en memoria: sobrevive a volver a elegir el horario y no va a ningún almacenamiento.
  const [datos, setDatos] = useState<DatosDelFormulario>(DATOS_VACIOS);

  useEffect(() => {
    horarioElegido.current = elecciones.horario;
  }, [elecciones.horario]);

  const servicio = negocio.servicios.find((s) => s.id === elecciones.servicioId) ?? null;
  const equipo = useMemo(
    () => (servicio === null ? [] : negocio.profesionales.filter((p) => servicio.profesionales.includes(p.id))),
    [negocio.profesionales, servicio],
  );
  const consultados = useMemo(() => {
    if (elecciones.profesionalId === null) return [];
    return elecciones.profesionalId === CUALQUIERA ? equipo : equipo.filter((p) => p.id === elecciones.profesionalId);
  }, [equipo, elecciones.profesionalId]);

  // Al volver a pedir los horarios (reintento, cambio de día a medianoche) la elección se revalida contra la respuesta nueva:
  // si el horario sigue libre se conserva con sus profesionales actuales; si no, se limpia y se avisa.
  const revalidarHorario = useCallback((libres: readonly Horario[]) => {
    const actual = horarioElegido.current;
    if (actual === null) return;
    const instante = instanteDe(actual.inicio)?.getTime();
    const vigente = libres.find((h) => instanteDe(h.inicio)?.getTime() === instante);
    if (vigente === undefined) {
      setAvisoHorario(AVISO_HORARIO_OCUPADO);
      setElecciones((e) => ({ ...e, horario: null }));
    } else if (vigente.profesionales.join() !== actual.profesionales.join()) {
      setElecciones((e) => ({ ...e, horario: vigente }));
    }
  }, []);

  // Al colapsar un paso el foco pasa al título del siguiente; al volver a abrirlo, a la opción elegida.
  useEffect(() => {
    if (enfocar === null) return;
    const seccion = { servicio: seccionServicio, profesional: seccionProfesional, horario: seccionHorario }[enfocar.paso].current;
    const elegida = enfocar.paso === "horario" ? null : seccion?.querySelector<HTMLElement>("input:checked");
    (elegida ?? seccion?.querySelector<HTMLElement>("h2"))?.focus();
  }, [enfocar]);

  if (negocio.servicios.length === 0) {
    return (
      <section className="paso paso-abierto" aria-labelledby={`${idBase}-vacio`}>
        <h2 id={`${idBase}-vacio`}>Reservar un turno</h2>
        <p className="paso-ayuda">Este negocio todavía no tiene servicios para reservar por internet.</p>
      </section>
    );
  }

  /** Tras elegir en un paso: con el puntero se colapsa y sigue el próximo; con el teclado queda abierto hasta "Listo". */
  const cerrarPaso = (paso: PasoColapsable, siguiente: PasoColapsable | "horario") => {
    if (conPuntero.current) {
      setEditando(null);
      setEnfocar({ paso: siguiente });
    } else {
      setEditando(paso);
    }
  };
  const cambiarPaso = (paso: PasoColapsable) => {
    setEditando(paso);
    setEnfocar({ paso });
  };
  const listo = (siguiente: PasoColapsable | "horario") => {
    setEditando(null);
    setEnfocar({ paso: siguiente });
  };
  const deQueSeElige = {
    onPointerDown: () => {
      conPuntero.current = true;
    },
    onKeyDown: () => {
      conPuntero.current = false;
    },
  };

  const elegirServicio = (s: Servicio) => {
    const unico = negocio.profesionales.filter((p) => s.profesionales.includes(p.id));
    // Un servicio con un solo profesional no necesita que lo elijan: queda elegido y se pasa directo al día y la hora.
    setAvisoHorario(null);
    setElecciones({ servicioId: s.id, profesionalId: unico.length === 1 ? (unico[0]?.id ?? null) : null, horario: null });
    cerrarPaso("servicio", unico.length === 1 ? "horario" : "profesional");
  };
  const elegirProfesional = (id: string) => {
    setAvisoHorario(null);
    setElecciones((e) => ({ ...e, profesionalId: id, horario: null }));
    cerrarPaso("profesional", "horario");
  };
  const elegirHorario = (horario: Horario) => {
    setAvisoHorario(null);
    setElecciones((e) => ({ ...e, horario }));
  };

  if (reservando && servicio !== null && elecciones.horario !== null) {
    return (
      <FlujoDeReserva
        slug={negocio.slug}
        negocio={negocio}
        servicio={servicio}
        horario={elecciones.horario}
        zona={zona}
        datos={datos}
        onDatos={setDatos}
        intento={intento}
        onCambiarHorario={() => setReservando(false)}
        onElegirOtro={(mensaje) => {
          setAvisoHorario(mensaje);
          setElecciones((e) => ({ ...e, horario: null }));
          setReservando(false);
        }}
        onTerminar={() => {
          setAvisoHorario(null);
          setElecciones({ servicioId: null, profesionalId: null, horario: null });
          setEditando(null);
          setReservando(false);
        }}
      />
    );
  }

  const faltante =
    servicio === null ? "el servicio" : elecciones.profesionalId === null ? "el profesional" : elecciones.horario === null ? "el día y el horario" : null;

  const estadoServicio = servicio === null || editando === "servicio" ? "abierto" : "hecho";
  const estadoProfesional =
    servicio === null ? "futuro" : elecciones.profesionalId === null || (editando === "profesional" && equipo.length > 1) ? "abierto" : "hecho";
  const hayHorarios = servicio !== null && consultados.length > 0;
  const completo = faltante === null && servicio !== null && elecciones.horario !== null;
  const momento = elecciones.horario === null ? null : momentoCorto(elecciones.horario.inicio, zona);

  return (
    <div className="pasos-de-reserva">
      <h2 className="titulo-de-reserva">Reservá tu turno</h2>
      <div className="pasos-columna">
        <PasoDeReserva
          ref={seccionServicio}
          {...deQueSeElige}
          numero={1}
          estado={estadoServicio}
          titulo="Elegí el servicio"
          rotulo="Servicio"
          valor={
            servicio !== null && (
              <>
                {servicio.nombre} · {formatearDuracion(servicio.duracion_minutos)} · <span className="no-cortar">{formatearPrecio(servicio.precio)}</span>
              </>
            )
          }
          textoCambiar="Cambiar servicio"
          onCambiar={negocio.servicios.length > 1 ? () => cambiarPaso("servicio") : undefined}
        >
          <fieldset className="grupo-opciones">
            <legend className="solo-lectores">Servicio</legend>
            <div className="opciones">
              {negocio.servicios.map((s) => {
                const sinEquipo = !negocio.profesionales.some((p) => s.profesionales.includes(p.id));
                const precio = formatearPrecio(s.precio);
                return (
                  <OpcionRadio
                    key={s.id}
                    nombre={`${idBase}-servicio`}
                    seleccionada={s.id === elecciones.servicioId}
                    deshabilitada={sinEquipo}
                    onElegir={() => elegirServicio(s)}
                  >
                    <span className="opcion-titulo">{s.nombre}</span>{" "}
                    <span className="opcion-detalle">
                      {formatearDuracion(s.duracion_minutos)}
                      {` · ${precio}`}
                      {sinEquipo && " · Sin profesionales por ahora"}
                    </span>
                  </OpcionRadio>
                );
              })}
            </div>
          </fieldset>
          {servicio !== null && (
            <Boton variante="secundario" className="boton-listo" onClick={() => listo(elecciones.profesionalId === null ? "profesional" : "horario")}>
              Listo
            </Boton>
          )}
        </PasoDeReserva>

        <PasoDeReserva
          ref={seccionProfesional}
          {...deQueSeElige}
          numero={2}
          estado={estadoProfesional}
          titulo="Elegí con quién"
          rotulo="Profesional"
          valor={elecciones.profesionalId === CUALQUIERA ? "Cualquiera" : consultados.map((p) => p.nombre).join(", ")}
          textoCambiar="Cambiar profesional"
          onCambiar={equipo.length > 1 ? () => cambiarPaso("profesional") : undefined}
        >
          {servicio === null ? (
            <p className="paso-ayuda">Primero elegí un servicio.</p>
          ) : (
            <>
              <fieldset className="grupo-opciones">
                <legend className="solo-lectores">Profesional</legend>
                <div className="opciones">
                  {equipo.length > 1 && (
                    <OpcionRadio
                      nombre={`${idBase}-profesional`}
                      seleccionada={elecciones.profesionalId === CUALQUIERA}
                      onElegir={() => elegirProfesional(CUALQUIERA)}
                    >
                      <span className="opcion-titulo">Cualquiera</span>{" "}
                      <span className="opcion-detalle">Ver los horarios de todo el equipo</span>
                    </OpcionRadio>
                  )}
                  {equipo.map((p) => (
                    <OpcionRadio
                      key={p.id}
                      nombre={`${idBase}-profesional`}
                      seleccionada={elecciones.profesionalId === p.id}
                      onElegir={() => elegirProfesional(p.id)}
                    >
                      <span className="opcion-titulo">{p.nombre}</span>
                    </OpcionRadio>
                  ))}
                </div>
              </fieldset>
              {elecciones.profesionalId !== null && (
                <Boton variante="secundario" className="boton-listo" onClick={() => listo("horario")}>
                  Listo
                </Boton>
              )}
            </>
          )}
        </PasoDeReserva>

        <PasoDeReserva ref={seccionHorario} numero={3} estado={hayHorarios ? "abierto" : "futuro"} titulo="Elegí el día y la hora">
          {!hayHorarios ? (
            <p className="paso-ayuda">{servicio === null ? "Primero elegí un servicio." : "Elegí con quién querés atenderte."}</p>
          ) : (
            <HorariosDelServicio
              key={`${servicio.id}|${elecciones.profesionalId}`}
              slug={negocio.slug}
              servicioId={servicio.id}
              profesionales={consultados}
              zonaHoraria={zona}
              elegido={elecciones.horario?.inicio ?? null}
              onElegir={elegirHorario}
              onActualizados={revalidarHorario}
            />
          )}
        </PasoDeReserva>

        {/* Lo que viene después de elegir el horario. */}
        <PasoDeReserva numero={4} estado="futuro" titulo="Tus datos" />
        <PasoDeReserva numero={5} estado="futuro" titulo="Código" />
      </div>

      <Tarjeta titulo="Tu turno" className={`resumen${completo ? " resumen-listo" : ""}`} aria-live="polite">
        {avisoHorario !== null && <p className="resumen-aviso">{avisoHorario}</p>}
        {!completo ? (
          <p>Falta elegir {faltante}.</p>
        ) : (
          <>
            {momento !== null && (
              <p className="resumen-linea" aria-hidden="true">
                {momento} · {servicio.nombre} · {formatearPrecio(servicio.precio)}
              </p>
            )}
            <ResumenDelTurno negocio={negocio} servicio={servicio} horario={elecciones.horario!} zona={zona} />
            <Boton
              className="resumen-reservar"
              onClick={() => {
                setEditando(null);
                setReservando(true);
              }}
            >
              Reservar este horario
            </Boton>
          </>
        )}
      </Tarjeta>

      <p className="enlace-mis-turnos">
        <Link to={`/${negocio.slug}/mis-turnos`} className="ui-enlace-suelto">¿Ya reservaste? Ver mis turnos</Link>
      </p>
    </div>
  );
}
