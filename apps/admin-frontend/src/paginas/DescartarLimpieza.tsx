import { useRef, useState, type FormEvent } from "react";
import { descartarLimpiezaCalendar } from "../api/panel";
import { esAccionCancelada, useReautenticar } from "../auth/Reautenticacion";
import { mensajeDeError } from "../compartido/useCarga";

interface Props {
  tenantId: string;
  eventId: string;
  alDescartar: () => void;
}

/** Descartar una limpieza de Calendar pendiente: motivo obligatorio y confirmación explícita antes de enviar. */
export function DescartarLimpieza({ tenantId, eventId, alDescartar }: Props) {
  const [abierto, setAbierto] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [trabajando, setTrabajando] = useState(false);
  const enCurso = useRef(false);
  const reautenticar = useReautenticar();

  async function confirmar(e: FormEvent) {
    e.preventDefault();
    if (enCurso.current) return;
    const limpio = motivo.trim();
    if (!limpio) {
      setError("El motivo es obligatorio");
      return;
    }
    enCurso.current = true;
    setTrabajando(true);
    setError(null);
    try {
      await reautenticar(() => descartarLimpiezaCalendar(tenantId, eventId, limpio));
      alDescartar();
    } catch (err) {
      setError(esAccionCancelada(err) ? "Cancelaste la verificación: la limpieza no se descartó." : mensajeDeError(err));
      enCurso.current = false;
      setTrabajando(false);
    }
  }

  if (!abierto) {
    return (
      <button type="button" onClick={() => setAbierto(true)}>
        Descartar
      </button>
    );
  }
  return (
    <form onSubmit={confirmar} className="confirmacion" aria-label={`Descartar limpieza ${eventId}`}>
      <p>
        Vas a descartar la limpieza del evento {eventId}: el proceso diario dejará de reintentarla y el evento queda sin
        anonimizar en Google Calendar.
      </p>
      <label>
        Motivo
        <input value={motivo} onChange={(e) => setMotivo(e.target.value)} />
      </label>
      <button type="submit" disabled={trabajando}>
        Confirmar descarte
      </button>
      <button type="button" onClick={() => setAbierto(false)} disabled={trabajando}>
        Cancelar
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
