import { useCallback, useId, useRef, useState } from "react";
import { listarProfesionales, type Profesional } from "../../api/catalogo";
import { BajaTerminada } from "../../compartido/bajas/BajaTerminada";
import { leerAntesDeLaBaja, leerComoQuedo, type AntesDeLaBaja, type BajaHecha } from "../../compartido/bajas/datosDeBaja";
import { LOS_RESUELVE_LA_AGENDA, turnosFuturos } from "../../compartido/bajas/textos";
import { usePuedeResolver } from "../../compartido/bajas/usePuedeResolver";
import { Boton } from "../../compartido/ui/Boton";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import { Hoja } from "../../compartido/ui/Hoja";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import "../../compartido/bajas/bajas.css";

const TEXTO = "No va a poder entrar al panel. Lo que hizo queda guardado.";
// El mismo texto haya o no otra invitación: si cambiara, diría que dos emails son de la misma persona.
const RECORDATORIO = "Revisá si quedan invitaciones pendientes en Equipo.";

interface Props {
  /** La cuenta que se desactiva. */
  staffId: string;
  nombre: string;
  /**
   * Desactiva la cuenta y, si corresponde, da de baja a quien atiende. Devuelve el error para mostrar en la hoja o, si
   * salió bien (o quien la abrió ya se ocupa de lo que pasó), `null`.
   */
  desactivar: (dejaDeAtender: boolean) => Promise<{ error: string } | { hecho: boolean }>;
  alCerrar: () => void;
  /** Se cierra la hoja de "Listo": se vuelve a la lista. */
  alTerminar: () => void;
}

/** "¿Desactivar a {nombre}?": si tiene un profesional activo vinculado, además pregunta si sigue atendiendo. */
export function HojaDesactivar({ staffId, nombre, desactivar, alCerrar, alTerminar }: Props) {
  const puedeResolver = usePuedeResolver();
  const cargar = useCallback(async () => {
    const vinculado: Profesional | undefined = (await listarProfesionales()).find((p) => p.tenant_user_id === staffId && p.is_active);
    return vinculado === undefined ? null : { profesional: vinculado, antes: await leerAntesDeLaBaja(vinculado.id, puedeResolver) };
  }, [staffId, puedeResolver]);
  const { carga, recargar } = useCarga(cargar);
  const [baja, setBaja] = useState<BajaHecha | null>(null);

  if (baja !== null) return <BajaTerminada baja={baja} alCerrar={alTerminar} />;
  return (
    <Pregunta
      titulo={`¿Desactivar a ${nombre}?`}
      cargado={carga.estado === "lista" ? { antes: carga.datos?.antes ?? null } : null}
      fallo={carga.estado === "error"}
      reintentar={recargar}
      alCerrar={alCerrar}
      confirmar={async (deja) => {
        const r = await desactivar(deja);
        if ("error" in r) return r.error;
        if (!r.hecho) return null;
        const vinculado = carga.estado === "lista" ? carga.datos : null;
        if (deja && vinculado !== null) setBaja(await leerComoQuedo(vinculado.profesional.name, vinculado.profesional.id, vinculado.antes));
        else alCerrar();
        return null;
      }}
    />
  );
}

interface PropsDePregunta {
  titulo: string;
  /** `null` mientras se busca; `antes: null` si la cuenta no tiene a quien atienda. */
  cargado: { antes: AntesDeLaBaja | null } | null;
  fallo: boolean;
  reintentar: () => void;
  confirmar: (deja: boolean) => Promise<string | null>;
  alCerrar: () => void;
}

function Pregunta({ titulo, cargado, fallo, reintentar, confirmar, alCerrar }: PropsDePregunta) {
  const nombreDelGrupo = useId();
  const [deja, setDeja] = useState<boolean | null>(null);
  const puedeResolver = usePuedeResolver();
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ocupado = useRef(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();
  const antes = cargado?.antes ?? null;

  async function aceptar(dejaDeAtender: boolean) {
    if (ocupado.current) return;
    ocupado.current = true;
    setEnviando(true);
    setError(null);
    const mensaje = await confirmar(dejaDeAtender);
    ocupado.current = false;
    setEnviando(false);
    if (mensaje !== null) {
      setError(mensaje);
      enfocar();
    }
  }

  const opcion = (valor: boolean, texto: string, detalle: string | null) => (
    <label className="opcion bajas-opcion">
      <input type="radio" name={nombreDelGrupo} checked={deja === valor} disabled={enviando} onChange={() => setDeja(valor)} />
      <span>
        <strong>{texto}</strong>
        {detalle !== null && <small>{detalle}</small>}
      </span>
    </label>
  );
  const futuros = antes === null || antes.total === null ? null : antes.total === 0 ? "No tiene turnos futuros." : `Tiene ${turnosFuturos(antes.total)}.`;
  // Sin nadie que atienda es la pregunta de siempre; con alguien, hay que elegir.
  const elegida = antes === null ? false : deja;

  return (
    <Hoja titulo={titulo} textoCerrar="Volver" bloqueada={enviando} alCerrar={alCerrar}>
      <div ref={contenido} className="bajas-hoja">
        <p>{TEXTO}</p>
        <p className="bajas-nota">{RECORDATORIO}</p>
        {fallo && <EstadoError mensaje="No pudimos cargar los turnos." alReintentar={reintentar} />}
        {!fallo && cargado === null && <EstadoCargando />}
        {antes !== null && (
          <fieldset className="bajas-pregunta">
            <legend>¿Sigue atendiendo?</legend>
            {opcion(false, "Sí, sigue atendiendo", "Sus turnos no cambian.")}
            {opcion(true, "No, deja de atender", futuros)}
          </fieldset>
        )}
        {antes !== null && deja === true && (
          <>
            <p>
              Ningún turno se cancela.
              {antes.conCalendario && " Se desconecta su Google Calendar y se borran de ahí los turnos futuros."}
            </p>
            {!puedeResolver && <p>{LOS_RESUELVE_LA_AGENDA}</p>}
          </>
        )}
        {error !== null && (
          <p data-resultado tabIndex={-1} role="alert" className="lista-error">
            {error}
          </p>
        )}
        {cargado !== null && (
          <Boton disabled={elegida === null || enviando} onClick={() => elegida !== null && void aceptar(elegida)}>
            {enviando
              ? elegida
                ? "Dando de baja…"
                : "Confirmando…"
              : antes === null
                ? "Sí, desactivar"
                : elegida
                  ? "Desactivar y dar de baja"
                  : "Desactivar"}
          </Boton>
        )}
      </div>
    </Hoja>
  );
}
