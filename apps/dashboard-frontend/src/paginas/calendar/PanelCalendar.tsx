import { useCallback, useEffect, useRef, useState } from "react";
import { desconectarCalendar, estadoCalendar, iniciarConexionCalendar } from "../../api/calendar";
import type { Profesional } from "../../api/catalogo";
import { ErrorApi } from "../../api/cliente";
import { erroresDeApi } from "../../compartido/errores";
import { FALLO_CALENDARIO, fallaElRetiro } from "../../compartido/bajas/textos";
import { CargaDeSeccion } from "../../compartido/EstadosDeSeccion";
import { ZONA_HORARIA } from "../../compartido/formato";
import { HojaDeConfirmacion } from "../../compartido/HojaDeConfirmacion";
import { esUrlHttps, irAUrlExterna } from "../../compartido/navegacion";
import { pedirSalida } from "../../compartido/salidas";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useSinSaber } from "../../compartido/useSinSaber";
import type { AvisoCalendar } from "./resultados";
import "../../compartido/bajas/bajas.css";

const diaYMes = (iso: string) =>
  new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "long", timeZone: ZONA_HORARIA }).format(new Date(iso));

const NO_DISPONIBLE = "La conexión con Google Calendar todavía no está disponible para este local. Avisá a soporte para que la active.";

/** Sin conexión o con un fallo del servidor no hay nada más que decir que no se conectó. */
const errorAlConectar = (e: unknown) =>
  e instanceof ErrorApi && e.estado !== 0 && e.estado < 500 ? e.message : "No se conectó. Probá de nuevo.";

interface Props {
  profesional: Profesional;
  /** Cómo volvió la conexión con Google, si volvió por este profesional. */
  aviso: AvisoCalendar | null;
  alLimpiarAviso: () => void;
  /** Ir a Google saca de la pantalla: si hay cambios sin guardar se pregunta y, al salir igual, se descartan. */
  alDescartarCambios: () => void;
}

/**
 * Tarjeta de Google Calendar dentro de la ficha del profesional. Conectarlo o cambiar de cuenta es solo del owner o del propio profesional
 * con permiso para ver turnos (`puede_conectar`, lo decide el backend); quien tiene `manage_staff` ve el estado y
 * puede desconectarlo.
 */
export function PanelCalendar({ profesional, aviso, alLimpiarAviso, alDescartarCambios }: Props) {
  const cargar = useCallback(() => estadoCalendar(profesional.id), [profesional.id]);
  const { carga, recargar } = useCarga(cargar);
  const [conectando, setConectando] = useState(false);
  const [confirmando, setConfirmando] = useState<"conectar" | "desconectar" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tarjeta, enfocar] = useFocoEnError<HTMLDivElement>();
  const duda = useSinSaber();
  // Si la ficha se cerró mientras se pedía la dirección, la respuesta ya no lleva a nadie a Google.
  const abierta = useRef(true);
  useEffect(() => {
    abierta.current = true;
    return () => {
      abierta.current = false;
    };
  }, []);

  function abrir(cual: "conectar" | "desconectar") {
    setError(null);
    alLimpiarAviso();
    setConfirmando(cual);
  }

  function fallo(mensaje: string) {
    setError(mensaje);
    setConectando(false);
    enfocar("[data-calendar-resultado]");
  }

  async function irAGoogle() {
    setConectando(true);
    try {
      const { url } = await iniciarConexionCalendar(profesional.id);
      if (!abierta.current) return;
      if (!esUrlHttps(url)) fallo("El servidor devolvió una dirección de conexión inválida. Avisá a soporte.");
      else irAUrlExterna(url);
    } catch (e) {
      fallo(errorAlConectar(e));
    }
  }

  function seguir() {
    setConfirmando(null);
    // Si hay que preguntar, el foco es de ese aviso: la tarjeta lo toma recién al salir.
    pedirSalida(() => {
      enfocar("h2");
      alDescartarCambios();
      void irAGoogle();
    });
    return null;
  }

  async function desconectar() {
    try {
      await desconectarCalendar(profesional.id);
    } catch (e) {
      const verComoQuedo = () => {
        recargar();
        enfocar("h2");
      };
      if (!duda.preguntar(e, () => estadoCalendar(profesional.id), verComoQuedo)) return erroresDeApi(e).general;
      setConfirmando(null);
      return null;
    }
    setConfirmando(null);
    recargar();
    enfocar("h2");
    return null;
  }

  return (
    <div ref={tarjeta} className="ajustes-tarjeta" role="region" aria-label={`Google Calendar de ${profesional.name}`}>
      <h2 tabIndex={-1}>Google Calendar</h2>
      {aviso && (
        <p role={aviso.tipo === "exito" ? "status" : "alert"} className={aviso.tipo === "exito" ? undefined : "lista-error"}>
          {aviso.texto}
        </p>
      )}
      <CargaDeSeccion
        carga={carga}
        que="el calendario"
        reintentar={() => {
          recargar();
          enfocar("h2");
        }}
      >
        {(estado) =>
          estado.conectado ? (
            <>
              <p>{estado.conectado_desde ? `Conectado desde el ${diaYMes(estado.conectado_desde)}.` : "Conectado."}</p>
              {estado.puede_conectar && (
                <>
                  {!estado.google_configurado && <p>{NO_DISPONIBLE}</p>}
                  {/* La misma conexión, sin desconectar antes: si se cancela o falla, queda la cuenta de ahora. */}
                  <Boton
                    variante="contorno"
                    className="lista-boton-corto"
                    disabled={conectando || !estado.google_configurado}
                    onClick={() => abrir("conectar")}
                  >
                    {conectando ? "Confirmando…" : "Cambiar de cuenta"}
                  </Boton>
                </>
              )}
              {/* Mientras se pide la dirección no se desconecta: el navegador iría igual a Google. */}
              <Boton variante="contorno" className="lista-boton-corto" disabled={conectando} onClick={() => abrir("desconectar")}>
                Desconectar
              </Boton>
            </>
          ) : (
            <>
              <p>No está conectado.</p>
              {fallaElRetiro(estado.retiro) && <p className="bajas-aviso">{FALLO_CALENDARIO}</p>}
              {!estado.puede_conectar && (
                <p className="lista-nota">
                  Solo puede conectarlo quien tenga permiso. Pedíselo a quien administra el negocio.
                </p>
              )}
              {!estado.google_configurado && estado.puede_conectar && (
                <p>{NO_DISPONIBLE}</p>
              )}
              {estado.puede_conectar && (
                <Boton
                  className="lista-boton-corto"
                  disabled={conectando || !estado.google_configurado}
                  onClick={() => abrir("conectar")}
                >
                  {conectando ? "Confirmando…" : "Conectar"}
                </Boton>
              )}
            </>
          )
        }
      </CargaDeSeccion>
      {error && (
        <p data-calendar-resultado tabIndex={-1} role="alert" className="lista-error">
          {error}
        </p>
      )}
      {duda.hoja}
      {confirmando === "conectar" && (
        <HojaDeConfirmacion
          titulo="Vas a ir a Google para dar el permiso."
          confirmar="Seguir"
          alConfirmar={seguir}
          alCerrar={() => setConfirmando(null)}
        />
      )}
      {confirmando === "desconectar" && (
        <HojaDeConfirmacion
          titulo={`¿Desconectar el calendario de ${profesional.name}?`}
          texto="Se deja de sincronizar. Los turnos de Agendemos no se borran."
          confirmar="Sí, desconectar"
          alConfirmar={desconectar}
          alCerrar={() => setConfirmando(null)}
        />
      )}
    </div>
  );
}
