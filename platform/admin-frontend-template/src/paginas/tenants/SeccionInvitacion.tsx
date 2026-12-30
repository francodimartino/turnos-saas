import { useRef, useState, type FormEvent } from "react";
import { ErrorApi } from "../../api/cliente";
import { reenviarInvitacion } from "../../api/panel";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { mensajeDeError } from "../../compartido/useCarga";

/** El mismo código cubre dos casos del backend: falta el email guardado o el dueño ya tiene cuenta. */
function mensajeDeReenvio(e: unknown): string {
  if (e instanceof ErrorApi && e.codigo === "invitacion_no_pendiente") {
    return e.message.includes("email")
      ? "No hay un email de invitación guardado: completá el email del dueño."
      : "El dueño ya tiene cuenta: no hay ninguna invitación pendiente.";
  }
  if (e instanceof ErrorApi && e.codigo === "tenant_no_encontrado") return "El negocio no existe o no tiene un dueño.";
  return mensajeDeError(e, "No se pudo reenviar la invitación");
}

/** Invitación pendiente del owner. Nombre y email del owner se pueden corregir (opcional); si no, se reenvía con lo guardado. */
export function SeccionInvitacion({
  tenantId,
  pendiente,
  alCambiar,
}: {
  tenantId: string;
  pendiente: boolean;
  alCambiar: () => void;
}) {
  const [email, setEmail] = useState("");
  const [nombre, setNombre] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const enCurso = useRef(false);
  const reautenticar = useReautenticar();

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (enCurso.current) return;
    enCurso.current = true;
    setError(null);
    setAviso(null);
    setOcupado(true);
    try {
      const r = await reautenticar(() =>
        reenviarInvitacion(tenantId, {
          ownerEmail: email.trim() || undefined,
          ownerNombre: nombre.trim() || undefined,
        }),
      );
      setEmail("");
      setNombre("");
      if (r.cuenta_existente)
        setAviso(
          "El email del dueño ya tenía cuenta: se le sumó este negocio, sin invitación nueva. Entra con la cuenta que ya tiene y se le avisa por email.",
        );
      else if (r.estado_invitacion === "ok") setAviso("Invitación enviada.");
      else setError("La invitación volvió a fallar. Probá de nuevo más tarde o corregí el email.");
    } catch (err) {
      setError(esAccionCancelada(err) ? "Cancelaste la verificación: la invitación no se reenvió." : mensajeDeReenvio(err));
    } finally {
      enCurso.current = false;
      setOcupado(false);
      alCambiar();
    }
  }

  // Una vez enviada deja de estar pendiente: se sigue mostrando solo el aviso de éxito.
  if (!pendiente && !aviso) return null;

  return (
    <form className="panel" onSubmit={(e) => void enviar(e)}>
      <h2>Invitación al dueño</h2>
      {pendiente && (
        <>
          <p>La invitación al dueño no se pudo enviar. El nombre y el email ya están guardados: alcanza con reenviarla. Si el email ya tiene cuenta, se le suma el negocio sin invitación nueva.</p>
          <label className="campo">
            Corregir el nombre del dueño (opcional)
            <input maxLength={120} autoComplete="off" value={nombre} onChange={(e) => setNombre(e.target.value)} />
          </label>
          <label className="campo">
            Corregir el email del dueño (opcional)
            <input
              type="email"
              maxLength={254}
              autoComplete="off"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button type="submit" disabled={ocupado}>
            Reenviar invitación
          </button>
        </>
      )}
      {aviso && <p role="status">{aviso}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
