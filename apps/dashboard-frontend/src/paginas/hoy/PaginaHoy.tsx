import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import { useSesion } from "../../auth/SesionContext";
import { tituloDia, horaDe } from "../../compartido/turnos/fechas";
import { usePuedeResolver } from "../../compartido/bajas/usePuedeResolver";
import { usePermiso } from "../../compartido/usePermiso";
import { AlgoSeTrabo } from "../../compartido/ui/Estados";
import { CargandoHoy, Reintentar } from "./EstadosDeHoy";
import { HojaDeMensajes, type TareaConMensajes } from "../../compartido/mensajes/HojaDeMensajes";
import { HojaRevisar } from "./HojaRevisar";
import { Onda } from "./Onda";
import { TalonDeTarea } from "./TalonDeTarea";
import { TalonSinAtencion } from "./TalonSinAtencion";
import { textosDeTarea } from "./textos";
import { useResumen } from "./useResumen";
import "./hoy.css";

const SIN_PERMISO = "Esta parte la maneja quien administra el negocio.";
const NO_CARGO = "No pudimos cargar tus turnos. Tus turnos siguen guardados.";

/** La pantalla de inicio del negocio: qué pasa hoy (`GET /hoy`), la onda del día y hasta tres tareas. */
export function PaginaHoy() {
  const { estado } = useSesion();
  // Lo que se ve es de una persona en un negocio: si cambia cualquiera de los dos se empieza de cero.
  const quien = estado.estado === "activa" ? `${estado.sesion.userId}|${estado.sesion.tenantId}` : "";
  return <Hoy key={quien} />;
}

function Hoy() {
  const puedeVer = usePermiso("view_bookings");
  const puedeActuar = usePermiso("approve_bookings");
  // Resolver turnos sin atención pide además poder moverlos.
  const puedeResolver = usePuedeResolver();
  const [hoja, setHoja] = useState<"revisar" | TareaConMensajes | null>(null);
  const seccion = useRef<HTMLElement>(null);
  // Lo que tenía el foco adentro de la pantalla justo antes de que cambie lo que se ve.
  const conElFoco = useRef<Element | null>(null);

  // Lo que se está mirando y a qué altura estaba, justo antes de aplicar datos que llegaron solos.
  const ancla = useRef<{ elemento: Element; alto: number } | null>(null);
  const anclar = useCallback((solo: boolean) => {
    const caja = seccion.current;
    if (caja === null) return;
    const conFoco = document.activeElement !== caja && caja.contains(document.activeElement) ? document.activeElement : null;
    conElFoco.current = conFoco;
    if (!solo) return;
    const elemento = conFoco ?? [...caja.querySelectorAll("[data-ancla], article")].find((x) => x.getBoundingClientRect().top >= 0);
    ancla.current = elemento ? { elemento, alto: elemento.getBoundingClientRect().top } : null;
  }, []);
  const { datos, error, cargando, recargar } = useResumen(puedeVer, { pausado: hoja !== null, alAplicar: anclar });

  // Si algo creció arriba de lo que se está mirando, se compensa el desplazamiento.
  useLayoutEffect(() => {
    const marca = ancla.current;
    ancla.current = null;
    if (marca === null || !marca.elemento.isConnected) return;
    const corrido = marca.elemento.getBoundingClientRect().top - marca.alto;
    if (corrido !== 0) window.scrollBy(0, corrido);
  }, [datos]);

  // Si lo que tenía el foco desapareció con una recarga, el foco queda en la pantalla y no en la página.
  // Solo en ese caso: a quien dejó el foco en otro lado no se lo trae de vuelta.
  useLayoutEffect(() => {
    const antes = conElFoco.current;
    conElFoco.current = null;
    if (antes === null || antes.isConnected || document.activeElement !== document.body) return;
    seccion.current?.focus({ preventScroll: true });
  }, [datos, error]);

  const prohibido = !puedeVer || (error instanceof ErrorApi && error.estado === 403);
  const sinConexion = error instanceof ErrorApi && error.codigo === "sin_conexion";
  // El servidor manda la de turnos sin atención primera y aparte del máximo de tres.
  const tareas = datos?.tareas.filter((t) => t.tipo !== "sin_atencion") ?? [];
  const sinAtencion = (puedeResolver && datos?.tareas.find((t) => t.tipo === "sin_atencion")) || null;

  return (
    <section
      ref={seccion}
      className="hoy"
      aria-label="Hoy"
      tabIndex={-1}
      data-foco-de-respaldo
    >
      {prohibido ? (
        <p>{SIN_PERMISO}</p>
      ) : datos === null ? (
        error === null ? (
          <CargandoHoy />
        ) : sinConexion ? (
          <div className="hoy-error">
            <p role="alert">Sin conexión. Revisá internet y probá de nuevo.</p>
            <Reintentar cargando={cargando} alReintentar={recargar} />
          </div>
        ) : (
          <AlgoSeTrabo
            className="hoy-error"
            claseTitulo=""
            titulo="h1"
            alerta="mensaje"
            mensaje={NO_CARGO}
            accion={<Reintentar cargando={cargando} alReintentar={recargar} />}
          />
        )
      ) : (
        <>
          {error !== null && (
            <div className="hoy-franja">
              <p role="alert">{sinConexion ? `Sin conexión. Ves lo último que se cargó, de las ${horaDe(datos.ahora)}.` : `Algo se trabó. ${NO_CARGO}`}</p>
              <Reintentar cargando={cargando} alReintentar={recargar} />
            </div>
          )}
          <p className="hoy-fecha" data-ancla>
            {tituloDia(datos.dia)} · {horaDe(datos.ahora)}
          </p>
          <h1 className="hoy-titular">
            <span className="hoy-linea1">{datos.titular.linea1}</span> <span className="hoy-linea2">{datos.titular.linea2}</span>
          </h1>
          {datos.onda.length > 0 && <Onda onda={datos.onda} hueco={datos.hueco} />}
          {tareas.length === 0 && sinAtencion === null ? (
            <p className="hoy-al-dia">Todo al día.</p>
          ) : (
            <div className="hoy-tareas">
              {sinAtencion !== null && <TalonSinAtencion tarea={sinAtencion} />}
              {tareas.slice(0, 3).map((tarea) => {
                const textos = textosDeTarea(tarea, datos.hueco, datos.ahora);
                return (
                  textos && (
                    <TalonDeTarea
                      key={tarea.tipo}
                      tarea={tarea}
                      textos={textos}
                      puedeActuar={puedeActuar}
                      sinConexion={sinConexion}
                      alActuar={() => setHoja(tarea.tipo === "aprobar" ? "revisar" : tarea)}
                    />
                  )
                );
              })}
            </div>
          )}
          {puedeActuar && hoja === "revisar" && <HojaRevisar alCerrar={() => setHoja(null)} alCambiar={recargar} />}
          {puedeActuar && hoja !== null && hoja !== "revisar" && (
            <HojaDeMensajes tarea={hoja} hueco={datos.hueco} alCerrar={() => setHoja(null)} alCambiar={recargar} />
          )}
        </>
      )}
    </section>
  );
}
