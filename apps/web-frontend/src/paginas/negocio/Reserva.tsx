import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { ahoraDelServidor } from "../../api/relojDelServidor";
import { diaCorto, diasEntre, fechaEnZona, fechaLarga, horaEnZona, instanteDe, numeroDeDia, sumarDias, zonaValida } from "../../compartido/horarios/fechas";
import type { EstadoDeHorarios, Horario } from "../../compartido/horarios/tipos";
import { Sello } from "../../compartido/ui/Sello";
import { Talon } from "./reserva/talon/Talon";
import { HorariosDelServicio, type AccionesDeHorarios } from "./HorariosDelServicio";
import { useLoEscrito } from "./reserva/useLoEscrito";
import { AlmacenDeIntento } from "./reserva/intento";
import { HojaDeEspera } from "./reserva/espera/HojaDeEspera";
import { FlujoDeReserva, type ReservaHecha } from "./reserva/FlujoDeReserva";
import { avisoDeEmail } from "./reserva/mensajes";
import { DetalleDelTurno, momentoDe, type Servicio } from "./reserva/turno";
import { CUALQUIERA, HojaDeEleccion, type Palabra } from "./reserva/HojaDeEleccion";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import "./reserva/reserva.css";

/** Mensaje cuando el horario elegido dejó de estar libre al volver a consultar. */
export const AVISO_HORARIO_OCUPADO = "El horario que habías elegido ya no está libre. Elegí otro.";

const mismoInstante = (a: string, b: string) => instanteDe(a)?.getTime() === instanteDe(b)?.getTime();

/**
 * La reserva de un negocio en una sola página: la frase con su talón, los datos, el código y el talón con el sello. El paso
 * va en el historial del navegador (Atrás vuelve uno) y lo escrito vive solo acá, en memoria.
 */
export function Reserva({ negocio }: { negocio: Negocio }) {
  const zona = zonaValida(negocio.zona_horaria);
  const conEquipo = useMemo(
    () => negocio.servicios.filter((s) => negocio.profesionales.some((p) => s.profesionales.includes(p.id))),
    [negocio],
  );
  const [servicioId, setServicioId] = useState(() => conEquipo[0]?.id ?? null);
  const [profesionalPedido, setProfesional] = useState<string>(CUALQUIERA);
  const servicio = conEquipo.find((s) => s.id === servicioId) ?? null;
  const equipo = useMemo(
    () => (servicio === null ? [] : negocio.profesionales.filter((p) => servicio.profesionales.includes(p.id))),
    [negocio.profesionales, servicio],
  );
  const profesionalId = equipo.length === 1 ? equipo[0]!.id : equipo.some((p) => p.id === profesionalPedido) ? profesionalPedido : CUALQUIERA;
  const consultados = useMemo(
    () => (profesionalId === CUALQUIERA ? equipo : equipo.filter((p) => p.id === profesionalId)),
    [equipo, profesionalId],
  );
  const candidatos = useMemo(() => consultados.map((p) => p.id), [consultados]);
  const clave = `${servicioId}|${profesionalId}`;

  const [horario, setHorarioElegido] = useState<Horario | null>(null);
  const horarioActual = useRef<Horario | null>(null);
  // Mientras nadie haya perdido su horario, la frase se completa sola con el primero libre.
  const completarSola = useRef(true);
  const [aviso, setAviso] = useState<string | null>(null);
  const setHorario = useCallback((h: Horario | null) => {
    horarioActual.current = h;
    setHorarioElegido(h);
  }, []);
  const [consulta, setConsulta] = useState<{ clave: string; estado: EstadoDeHorarios } | null>(null);
  const estado: EstadoDeHorarios = consulta?.clave === clave ? consulta.estado : { tipo: "cargando" };
  const accionesRef = useRef<AccionesDeHorarios | null>(null);

  // Cada respuesta nueva completa la frase o revalida lo elegido: si sigue libre se conserva; si no, se limpia y se avisa.
  const alConsultar = useCallback(
    (nuevo: EstadoDeHorarios) => {
      setConsulta({ clave, estado: nuevo });
      if (nuevo.tipo !== "listo") return;
      const actual = horarioActual.current;
      if (actual === null) {
        if (completarSola.current) setHorario(nuevo.horarios[0] ?? null);
        return;
      }
      const vigente = nuevo.horarios.find((h) => mismoInstante(h.inicio, actual.inicio));
      if (vigente === undefined) {
        completarSola.current = false;
        setHorario(null);
        setAviso(AVISO_HORARIO_OCUPADO);
      } else if (vigente.profesionales.join() !== actual.profesionales.join()) {
        setHorario(vigente);
      }
    },
    [clave, setHorario, setAviso],
  );

  const [abierta, setAbierta] = useState<Palabra | null>(null);
  const [enEspera, setEnEspera] = useState(false);
  // La clave del intento de reserva sobrevive a volver a la frase: un reintento tras un corte no duplica el turno.
  const [intento] = useState(() => new AlmacenDeIntento(negocio.slug));
  const persona = useLoEscrito(intento);
  const [hecha, setHecha] = useState<ReservaHecha | null>(null);

  const ubicacion = useLocation();
  const navegar = useNavigate();
  const pedido = (ubicacion.state as { reserva?: unknown } | null)?.reserva;
  const nivel = pedido === 2 || pedido === 3 ? pedido : 1;
  const irA = (n: 2 | 3) => navegar(ubicacion.pathname, { state: { reserva: n } });
  // Al recargar, lo escrito ya no está: el historial no puede decir que se iba por otro paso.
  const limpiado = useRef(false);
  useEffect(() => {
    if (limpiado.current) return;
    limpiado.current = true;
    if (nivel !== 1) navegar(ubicacion.pathname, { replace: true, state: null });
  }, [nivel, navegar, ubicacion.pathname]);

  const titulo = useRef<HTMLHeadingElement>(null);
  // La frase es el título a la vista y lleva nombres cargados por el local.
  const frase = useRef<HTMLParagraphElement>(null);
  useTituloAjustado(frase, ".palabra");
  const enFrase = hecha === null && (nivel === 1 || horario === null || servicio === null);
  const previo = useRef({ enFrase, hayHoja: false });
  // Al volver a la frase (no la primera vez) el foco va a su título, salvo que haya una hoja abierta: ahí es de la hoja.
  // Si al cerrarla no quedó a quién devolverlo (quien la abrió ya no está), también va al título.
  useEffect(() => {
    const antes = previo.current;
    previo.current = { enFrase, hayHoja: abierta !== null || enEspera };
    if (!enFrase || abierta !== null || enEspera) return;
    if (!antes.enFrase || (antes.hayHoja && document.activeElement === document.body)) titulo.current?.focus();
  }, [enFrase, abierta, enEspera]);

  const volverALaFrase = () => {
    if (nivel !== 1) void navegar(1 - nivel);
  };

  if (conEquipo.length === 0 || servicio === null) {
    return <p className="reserva-texto reserva-centrado">Este local todavía no carga turnos online.</p>;
  }

  if (hecha !== null) {
    return (
      <Final
        negocio={negocio}
        servicio={servicio}
        hecha={hecha}
        zona={zona}
        onOtra={() => {
          completarSola.current = true;
          setHorario(null);
          setAviso(null);
          setHecha(null);
          volverALaFrase();
        }}
      />
    );
  }

  const nombresDelHorario = consultados.filter((p) => horario?.profesionales.includes(p.id)).map((p) => p.nombre);
  const nombreProfesional = profesionalId === CUALQUIERA ? "cualquiera" : (consultados[0]?.nombre ?? "cualquiera");

  if (!enFrase && horario !== null) {
    return (
      <FlujoDeReserva
        slug={negocio.slug}
        negocio={negocio}
        servicio={servicio}
        horario={horario}
        candidatos={candidatos}
        zona={zona}
        persona={persona}
        intento={intento}
        nivel={nivel as 2 | 3}
        onCodigoEnviado={() => void irA(3)}
        onVolver={() => void navegar(-1)}
        onElegirOtro={(motivo) => {
          completarSola.current = false;
          setAviso(motivo);
          setHorario(null);
          volverALaFrase();
        }}
        onVerTodos={() => {
          completarSola.current = false;
          setHorario(null);
          setAbierta("todos");
          volverALaFrase();
        }}
        onCambiarHorario={(h) => {
          // Se tocó un horario de una persona en particular: la frase pasa a decir la misma, para no mezclarlos al volver.
          setHorario(h);
          if (equipo.length > 1) setProfesional(h.profesionales[0]!);
        }}
        onReservado={(resultado) => {
          setHecha(resultado);
          volverALaFrase();
        }}
      />
    );
  }

  const momento = horario === null ? null : momentoDe(horario.inicio, zona);
  const dia = horario === null ? null : palabraDelDia(horario.inicio, zona);
  const sinLugar = estado.tipo === "listo" && estado.horarios.length === 0;
  const sinPalabra = estado.tipo === "cargando" ? "…" : "elegí";
  const sinLugarEse = (fecha: string) => {
    if (estado.tipo !== "listo" || estado.aviso !== null || fecha < estado.hoy || fecha >= sumarDias(estado.hoy, estado.dias)) return false;
    return !estado.horarios.some((h) => {
      const instante = instanteDe(h.inicio);
      return instante !== null && fechaEnZona(instante, zona) === fecha;
    });
  };
  const palabra = (nombre: Palabra, rotulo: string, texto: string, accesible = texto) => (
    <button type="button" className="palabra" aria-haspopup="dialog" aria-label={`${rotulo}: ${accesible}`} onClick={() => setAbierta(nombre)}>
      {texto}
    </button>
  );

  return (
    <section className="reserva-paso flujo-reserva" aria-labelledby="frase-titulo">
      <HorariosDelServicio
        key={clave}
        slug={negocio.slug}
        servicioId={servicio.id}
        profesionales={consultados}
        zonaHoraria={zona}
        onEstado={alConsultar}
        accionesRef={accionesRef}
      />
      <h2 id="frase-titulo" className="solo-lectores" ref={titulo} tabIndex={-1}>
        Reservá tu turno
      </h2>
      {aviso !== null && (
        <p role="alert" className="mensaje-error">
          {aviso}
        </p>
      )}
      <p ref={frase} className="frase">
        Quiero {servicio.articulo} {palabra("servicio", "Servicio", enMinuscula(servicio.nombre), servicio.nombre)} con{" "}
        {palabra("profesional", "Profesional", nombreProfesional)} el {palabra("dia", "Día", dia ?? sinPalabra, momento?.fecha)} a{" "}
        {momento?.hora.startsWith("01:") ? "la" : "las"} {palabra("hora", "Hora", momento?.hora ?? sinPalabra)}
      </p>
      <Talon
        ranura
        hora={momento?.hora}
        fecha={momento?.fecha}
        detalle={
          <DetalleDelTurno servicio={servicio} profesional={nombresDelHorario.length === 1 ? nombresDelHorario[0]! : nombreProfesional} />
        }
      >
        {horario === null && estado.tipo === "cargando" && <p role="status">Buscando horarios…</p>}
        {horario === null && estado.tipo === "listo" && <p>{sinLugar ? "No queda lugar por ahora." : "Elegí el día y la hora."}</p>}
      </Talon>
      {estado.tipo === "error" && (
        <>
          <p role="alert" className="mensaje-error">
            {estado.mensaje}
          </p>
          <button type="button" className="reserva-enlace" onClick={() => accionesRef.current?.reintentar()}>
            Reintentar
          </button>
        </>
      )}
      {estado.tipo === "listo" && estado.aviso !== null && (
        <>
          <p role="alert" className="mensaje-error">
            {estado.aviso}
          </p>
          <button type="button" className="reserva-enlace" onClick={() => accionesRef.current?.reintentar()}>
            Reintentar
          </button>
        </>
      )}
      <button
        type="button"
        className="reserva-principal"
        disabled={horario === null}
        onClick={() => {
          setAviso(null);
          void irA(2);
        }}
      >
        Dale, reservar
      </button>
      <button type="button" className="reserva-enlace" aria-haspopup="dialog" onClick={() => setAbierta("todos")}>
        Ver todos los horarios
      </button>
      {estado.tipo === "listo" && (
        <button type="button" className="reserva-enlace" aria-haspopup="dialog" onClick={() => setEnEspera(true)}>
          ¿No te sirve ninguno? Anotate en la lista de espera
        </button>
      )}
      {enEspera && (
        <HojaDeEspera
          slug={negocio.slug}
          zona={zona}
          servicio={servicio}
          profesional={{ id: profesionalId === CUALQUIERA ? null : profesionalId, nombre: nombreProfesional }}
          diaInicial={fechaEnZona(instanteDe(horario?.inicio ?? "") ?? ahoraDelServidor(), zona)}
          ultimaFecha={estado.tipo === "listo" ? (estado.masFechas?.ultimaFecha ?? null) : null}
          sinLugar={sinLugarEse}
          lo={persona}
          onCerrar={() => setEnEspera(false)}
        />
      )}
      {abierta !== null && (
        <HojaDeEleccion
          palabra={abierta}
          negocio={negocio}
          servicio={servicio}
          equipo={equipo}
          profesionalId={profesionalId}
          estado={estado}
          zona={zona}
          horario={horario}
          onCerrar={() => setAbierta(null)}
          onServicio={(s) => {
            if (s.id !== servicio.id) {
              completarSola.current = true;
              setHorario(null);
              setAviso(null);
              setServicioId(s.id);
              setProfesional(CUALQUIERA);
            }
            setAbierta(null);
          }}
          onProfesional={(id) => {
            if (id !== profesionalId) {
              completarSola.current = true;
              setHorario(null);
              setAviso(null);
              setProfesional(id);
            }
            setAbierta(null);
          }}
          onHorario={(h) => {
            setAviso(null);
            setHorario(h);
          }}
          onReintentar={() => accionesRef.current?.reintentar()}
          onVerMas={() => accionesRef.current?.verMas()}
        />
      )}
    </section>
  );
}

function enMinuscula(nombre: string): string {
  // Una sigla ("VIP") se deja como está.
  return /^\p{Lu}\p{Lu}/u.test(nombre) ? nombre : nombre.charAt(0).toLocaleLowerCase("es-AR") + nombre.slice(1);
}

/** "miércoles"; si es de acá a más de seis días, con el número para no confundirlo con el más próximo. */
function palabraDelDia(inicio: string, zona: string): string | null {
  const instante = instanteDe(inicio);
  if (instante === null) return null;
  const fecha = fechaEnZona(instante, zona);
  const nombre = fechaLarga(fecha).split(" ")[0]!;
  return diasEntre(fechaEnZona(ahoraDelServidor(), zona), fecha) > 6 ? `${diaCorto(fecha)} ${numeroDeDia(fecha)}/${Number(fecha.slice(5, 7))}` : nombre;
}

/** El talón con el sello: solo se llega acá con la respuesta del servidor. */
function Final({
  negocio,
  servicio,
  hecha,
  zona,
  onOtra,
}: {
  negocio: Negocio;
  servicio: Servicio;
  hecha: ReservaHecha;
  zona: string;
  onOtra: () => void;
}) {
  const { reserva } = hecha;
  const pendiente = reserva.estado === "pending";
  const momento = momentoDe(reserva.inicio, zona);
  const vence = reserva.vence_en === null ? null : instanteDe(reserva.vence_en);
  const email = avisoDeEmail(reserva.estado, hecha.email);
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  useTituloAjustado(titulo);
  return (
    <section className="reserva-paso flujo-reserva" aria-labelledby="final-titulo">
      <Talon
        ranura
        hora={momento?.hora}
        fecha={momento?.fecha}
        detalle={<DetalleDelTurno servicio={servicio} nombre={reserva.servicio} profesional={reserva.profesional} />}
        sello={
          <Sello texto={pendiente ? "EN ESPERA" : "AGENDADO"} variante="agendado" anuncia={false} className={pendiente ? "cliente-sello-en-espera" : undefined} />
        }
      />
      <h2 id="final-titulo" className="reserva-titulo" ref={titulo} tabIndex={-1}>
        {pendiente ? "Falta el OK del local." : hecha.nombre === null ? "Listo." : `Listo, ${hecha.nombre}.`}
      </h2>
      {pendiente ? (
        <p className="reserva-texto">
          {vence === null
            ? `${negocio.nombre} tiene que confirmarlo.`
            : `${negocio.nombre} tiene hasta el ${fechaLarga(fechaEnZona(vence, zona))} a las ${horaEnZona(vence, zona)}.`}{" "}
          Te avisamos por email.
        </p>
      ) : (
        <p className="reserva-texto">{email ?? "Tu turno está confirmado."}</p>
      )}
      <Link to={`/${negocio.slug}/mis-turnos`} className="reserva-principal ui-boton">
        {pendiente ? "Ver mis turnos" : "Cambiar algo"}
      </Link>
      <button type="button" className="reserva-enlace" onClick={onOtra}>
        Hacer otra reserva
      </button>
    </section>
  );
}
