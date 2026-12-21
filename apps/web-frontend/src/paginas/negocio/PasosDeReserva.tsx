import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { instanteDe, zonaValida } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { formatearDuracion, formatearPrecio } from "./formatos";
import { DATOS_VACIOS, type DatosDelFormulario } from "./reserva/datos";
import { AlmacenDeIntento } from "./reserva/intento";
import { FlujoDeReserva } from "./reserva/FlujoDeReserva";
import { ResumenDelTurno } from "./ResumenDelTurno";
import { HorariosDelServicio } from "./HorariosDelServicio";
import { OpcionRadio } from "./OpcionRadio";

/** `"cualquiera"` pide los horarios de todo el equipo del servicio. */
const CUALQUIERA = "cualquiera";

interface Elecciones {
  servicioId: string | null;
  /** Id del profesional o `CUALQUIERA`. */
  profesionalId: string | null;
  horario: Horario | null;
}

type Servicio = Negocio["servicios"][number];

/** Mensaje cuando el horario elegido dejó de estar libre al volver a consultar. */
export const AVISO_HORARIO_OCUPADO = "El horario que habías elegido ya no está libre. Elegí otro.";

/** Servicio, profesional y día y hora de un turno, en ese orden: cada paso se habilita cuando están los anteriores. */
export function PasosDeReserva({ negocio }: { negocio: Negocio }) {
  const idBase = useId();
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

  if (negocio.servicios.length === 0) {
    return (
      <section className="paso" aria-labelledby={`${idBase}-vacio`}>
        <h2 id={`${idBase}-vacio`}>Reservar un turno</h2>
        <p className="paso-ayuda">Este negocio todavía no tiene servicios para reservar por internet.</p>
      </section>
    );
  }

  const elegirServicio = (s: Servicio) => {
    const unico = negocio.profesionales.filter((p) => s.profesionales.includes(p.id));
    // Un servicio con un solo profesional no necesita que lo elijan: queda elegido y se pasa directo al día y la hora.
    setAvisoHorario(null);
    setElecciones({ servicioId: s.id, profesionalId: unico.length === 1 ? (unico[0]?.id ?? null) : null, horario: null });
  };
  const elegirProfesional = (id: string) => {
    setAvisoHorario(null);
    setElecciones((e) => ({ ...e, profesionalId: id, horario: null }));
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
          setReservando(false);
        }}
      />
    );
  }

  const faltante =
    servicio === null ? "el servicio" : elecciones.profesionalId === null ? "el profesional" : elecciones.horario === null ? "el día y el horario" : null;

  return (
    <div className="pasos-de-reserva">
      <section className="paso" aria-labelledby={`${idBase}-servicio`}>
        <h2 id={`${idBase}-servicio`}>
          <span className="paso-numero" aria-hidden="true">
            1
          </span>
          Elegí el servicio
        </h2>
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
                    {precio !== null && ` · ${precio}`}
                    {sinEquipo && " · Sin profesionales por ahora"}
                  </span>
                </OpcionRadio>
              );
            })}
          </div>
        </fieldset>
      </section>

      <section className="paso" aria-labelledby={`${idBase}-profesional`}>
        <h2 id={`${idBase}-profesional`}>
          <span className="paso-numero" aria-hidden="true">
            2
          </span>
          Elegí con quién
        </h2>
        {servicio === null ? (
          <p className="paso-ayuda">Primero elegí un servicio.</p>
        ) : (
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
        )}
      </section>

      <section className="paso" aria-labelledby={`${idBase}-horario`}>
        <h2 id={`${idBase}-horario`}>
          <span className="paso-numero" aria-hidden="true">
            3
          </span>
          Elegí el día y la hora
        </h2>
        {servicio === null || consultados.length === 0 ? (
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
      </section>

      <section className="resumen" aria-labelledby={`${idBase}-resumen`} aria-live="polite">
        <h2 id={`${idBase}-resumen`}>Tu turno</h2>
        {avisoHorario !== null && <p className="resumen-aviso">{avisoHorario}</p>}
        {faltante !== null ? (
          <p>Falta elegir {faltante}.</p>
        ) : (
          servicio !== null &&
          elecciones.horario !== null && (
            <>
              <ResumenDelTurno negocio={negocio} servicio={servicio} horario={elecciones.horario} zona={zona} />
              <button type="button" className="boton" onClick={() => setReservando(true)}>
                Reservar este horario
              </button>
            </>
          )
        )}
      </section>

      <p className="enlace-mis-turnos">
        <Link to={`/${negocio.slug}/mis-turnos`}>¿Ya reservaste? Ver mis turnos</Link>
      </p>
    </div>
  );
}
