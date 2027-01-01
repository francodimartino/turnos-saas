import { useCallback, useRef, useState } from "react";
import type { Profesional } from "../../api/catalogo";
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

type Resultado = { ok: boolean; error: string | null };

interface Props {
  /** `inactivar`: se guardó con "Activo" destildado. `eliminar`: "Eliminar profesional". */
  modo: "inactivar" | "eliminar";
  profesional: Profesional;
  guardarBaja: () => Promise<Resultado>;
  inactivar: () => Promise<Resultado>;
  eliminar: () => Promise<"borrado" | "en_uso" | { error: string | null }>;
  alCerrar: () => void;
  /** Se cierra la hoja de "Listo": se vuelve a la lista. */
  alTerminar: () => void;
}

/**
 * La baja de quien atiende. Con turnos futuros nunca se borra: queda inactivo. Sin turnos, "Eliminar" borra, y si el
 * servidor no puede (historial, horarios o servicios) también queda inactivo y se dice.
 */
export function HojaBajaProfesional({ modo, profesional, guardarBaja, inactivar, eliminar, alCerrar, alTerminar }: Props) {
  const puedeResolver = usePuedeResolver();
  const { id, name } = profesional;
  // Se lee una vez por apertura: guardar cambia lo que hay, no lo que se preguntó.
  const cargar = useCallback(() => leerAntesDeLaBaja(id, puedeResolver), [id, puedeResolver]);
  const { carga, recargar } = useCarga(cargar);
  const [hecha, setHecha] = useState<{ baja: BajaHecha; explicacion?: string } | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ocupado = useRef(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();

  if (hecha !== null) return <BajaTerminada baja={hecha.baja} explicacion={hecha.explicacion} alCerrar={alTerminar} />;

  const antes: AntesDeLaBaja | null = carga.estado === "lista" ? carga.datos : null;
  // Borrar: sin turnos futuros (o sin poder saberlo, y entonces decide el servidor). Mientras se busca, la pregunta es
  // la del botón que se tocó.
  const borra = modo === "eliminar" && !((antes?.total ?? 0) > 0);
  const pregunta = borra ? `¿Eliminar ${name}?` : `¿${name} deja de atender?`;

  async function terminar(datos: AntesDeLaBaja, explicacion?: string) {
    const baja = await leerComoQuedo(name, id, datos);
    setHecha(explicacion === undefined ? { baja } : { baja, explicacion });
  }

  async function confirmar(datos: AntesDeLaBaja) {
    if (ocupado.current) return;
    ocupado.current = true;
    setEnviando(true);
    setError(null);
    let mensaje: string | null = null;
    if (modo === "inactivar") {
      const r = await guardarBaja();
      if (r.ok) await terminar(datos);
      else mensaje = r.error;
    } else if (!borra) {
      const r = await inactivar();
      if (r.ok) await terminar(datos);
      else mensaje = r.error;
    } else {
      const r = await eliminar();
      if (r === "en_uso") {
        const yaEstaba = !profesional.is_active;
        const i = await inactivar();
        if (i.ok) await terminar(datos, `No se puede eliminar porque tiene historial, horarios o servicios: ${yaEstaba ? "sigue" : "quedó"} inactivo.`);
        else mensaje = i.error;
      } else if (r !== "borrado") mensaje = r.error;
    }
    ocupado.current = false;
    setEnviando(false);
    if (mensaje !== null) {
      setError(mensaje);
      enfocar();
    }
  }

  return (
    <Hoja titulo={pregunta} textoCerrar="Volver" bloqueada={enviando} alCerrar={alCerrar}>
      <div ref={contenido} className="bajas-hoja">
        {carga.estado === "cargando" && <EstadoCargando />}
        {carga.estado === "error" && <EstadoError mensaje="No pudimos cargar los turnos." alReintentar={recargar} />}
        {antes !== null && (
          <>
            {antes.total === 0 && <p>No tiene turnos futuros.</p>}
            {antes.total !== null && antes.total > 0 && (
              <p>
                Tiene <strong>{turnosFuturos(antes.total)}</strong>.{" "}
                {antes.total === 1 ? "No se cancela: queda a su nombre hasta que lo resuelvas." : "Ninguno se cancela: quedan a su nombre hasta que los resuelvas."}
              </p>
            )}
            {antes.total === null && !borra && <p>Ningún turno se cancela.</p>}
            {!puedeResolver && <p>{LOS_RESUELVE_LA_AGENDA}</p>}
            {antes.conCalendario && <p>Se desconecta su Google Calendar y se borran de ahí los turnos futuros.</p>}
            {profesional.tenant_user_id && <p className="bajas-nota">Su acceso al panel no cambia. Se saca desde Equipo.</p>}
            {error !== null && (
              <p data-resultado tabIndex={-1} role="alert" className="lista-error">
                {error}
              </p>
            )}
            <Boton disabled={enviando} onClick={() => void confirmar(antes)}>
              {enviando ? (borra ? "Confirmando…" : "Dando de baja…") : borra ? "Sí, eliminar" : "Dar de baja"}
            </Boton>
          </>
        )}
      </div>
    </Hoja>
  );
}
