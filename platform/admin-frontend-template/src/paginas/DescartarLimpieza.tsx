import { useRef, useState, type FormEvent } from "react";
import { descartarLimpiezaCalendar } from "../api/panel";
import { esAccionCancelada, useReautenticar } from "../auth/Reautenticacion";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { mensajeDeError } from "../compartido/useCarga";

interface Props {
  tenantId: string;
  eventId: string;
  /** Calendario de la limpieza (nulo: sin conexión conocida). Sin indicarlo se descartan todas las del evento. */
  conexion?: string | null;
  alDescartar: () => void;
}

/** Descartar una limpieza de Calendar pendiente: motivo obligatorio y confirmación explícita antes de enviar. */
export function DescartarLimpieza({ tenantId, eventId, conexion, alDescartar }: Props) {
  const [abierto, setAbierto] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [errorDeMotivo, setErrorDeMotivo] = useState<string | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const [trabajando, setTrabajando] = useState(false);
  const enCurso = useRef(false);
  const reautenticar = useReautenticar();

  async function confirmar(e: FormEvent) {
    e.preventDefault();
    if (enCurso.current) return;
    const limpio = motivo.trim();
    if (!limpio) {
      setErrorDeMotivo("El motivo es obligatorio");
      campo.current?.focus();
      return;
    }
    enCurso.current = true;
    setTrabajando(true);
    setError(null);
    try {
      await reautenticar(() => descartarLimpiezaCalendar(tenantId, eventId, limpio, conexion));
      alDescartar();
    } catch (err) {
      setError(esAccionCancelada(err) ? "Cancelaste la verificación: la limpieza no se descartó." : mensajeDeError(err));
      enCurso.current = false;
      setTrabajando(false);
    }
  }

  if (!abierto) {
    return (
      <Boton variante="secundario" onClick={() => setAbierto(true)}>
        Descartar
      </Boton>
    );
  }
  return (
    <form onSubmit={confirmar} className="confirmacion" aria-label={`Descartar limpieza ${eventId}`} noValidate>
      <p>
        Vas a descartar la limpieza del evento {eventId}: el proceso diario dejará de reintentarla y el evento queda sin
        anonimizar en Google Calendar.
      </p>
      <Campo
        ref={campo}
        etiqueta="Motivo"
        value={motivo}
        error={errorDeMotivo ?? undefined}
        onChange={(e) => {
          setMotivo(e.target.value);
          setErrorDeMotivo(null);
        }}
      />
      <div className="hoja-botones">
        <Boton type="submit" disabled={trabajando}>
          {trabajando ? "Confirmando…" : "Confirmar descarte"}
        </Boton>
        <Boton variante="secundario" onClick={() => setAbierto(false)} disabled={trabajando}>
          Volver
        </Boton>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
