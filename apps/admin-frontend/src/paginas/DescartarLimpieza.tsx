import { useRef, useState, type FormEvent } from "react";
import { descartarLimpiezaCalendar } from "../api/panel";
import { esAccionCancelada, useReautenticar } from "../auth/Reautenticacion";
import { mensajeDeError } from "../compartido/useCarga";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";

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
      <Boton variante="secundario" onClick={() => setAbierto(true)}>
        Descartar
      </Boton>
    );
  }
  return (
    <form onSubmit={confirmar} className="confirmacion" aria-label={`Descartar limpieza ${eventId}`}>
      <p>
        Vas a descartar la limpieza del evento {eventId}: el proceso diario dejará de reintentarla y el evento queda sin
        anonimizar en Google Calendar.
      </p>
      <Campo etiqueta="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
      <div className="acciones">
        <Boton type="submit" variante="peligro" disabled={trabajando}>
          Confirmar descarte
        </Boton>
        <Boton variante="secundario" onClick={() => setAbierto(false)} disabled={trabajando}>
          Cancelar
        </Boton>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
