import { useRef, useState } from "react";
import { resetearTotpOwner } from "../../api/panel";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { MOTIVO_MAXIMO } from "../../api/panel";
import { largoDelMotivo } from "../impersonacion/motivo";

/** Mensaje propio de cada error del backend; no refleja el motivo escrito ni el texto que manda el servidor. */
const MENSAJES_DE_ERROR: Readonly<Record<string, string>> = {
  motivo_invalido: "El motivo no es válido: tiene que tener entre 1 y 500 caracteres.",
  owner_sin_cuenta: "El owner todavía no tiene cuenta: no hay un TOTP para resetear.",
  owner_no_disponible: "No se encontró al owner del negocio.",
  usuario_no_es_owner: "Ese usuario no es el owner del negocio.",
  tenant_no_encontrado: "El negocio ya no existe.",
  auth_no_disponible: "No se pudo contactar al servicio de autenticación: el TOTP no se reseteó. Probá de nuevo en unos minutos.",
  sesiones_no_cerradas: "Se borró el TOTP pero no se pudieron cerrar todas las sesiones del owner. Volvé a intentarlo para cerrarlas.",
};

const MENSAJE_GENERICO = "No se pudo resetear el TOTP. Probá de nuevo en unos minutos.";

export function mensajeDeResetTotp(e: unknown): string {
  return (e instanceof ErrorApi && MENSAJES_DE_ERROR[e.codigo]) || MENSAJE_GENERICO;
}

interface Props {
  tenantId: string;
  ownerNombre: string | null;
  ownerEmail: string | null;
}

/**
 * Reset del TOTP del owner (cuando perdió el dispositivo). Pide confirmación explícita con el owner a la vista y un
 * motivo; si hace falta, el código TOTP del admin lo pide el diálogo de reautenticación común.
 */
export function SeccionResetTotp({ tenantId, ownerNombre, ownerEmail }: Props) {
  const [confirmando, setConfirmando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const enCurso = useRef(false);
  const reautenticar = useReautenticar();

  const identidad = [ownerNombre, ownerEmail].filter((x) => x && x.trim() !== "").join(" · ") || "el owner del negocio";
  const limpio = motivo.trim();
  const errorMotivo =
    limpio === ""
      ? "Escribí el motivo del reseteo."
      : largoDelMotivo(limpio) > MOTIVO_MAXIMO
        ? `El motivo puede tener hasta ${MOTIVO_MAXIMO} caracteres.`
        : null;

  function abrir() {
    setError(null);
    setExito(null);
    setMotivo("");
    setConfirmando(true);
  }

  function cancelar() {
    if (enCurso.current) return;
    setConfirmando(false);
    setError(null);
  }

  async function confirmar() {
    if (enCurso.current || errorMotivo !== null) return;
    enCurso.current = true;
    setEnviando(true);
    setError(null);
    try {
      const r = await reautenticar(() => resetearTotpOwner(tenantId, limpio));
      setExito(
        `TOTP reseteado. Se borraron ${r.factores_eliminados} factor(es) y se cerraron ${r.sesiones_cerradas} sesión(es) del owner; al volver a ingresar va a tener que configurar un TOTP nuevo.`,
      );
      setConfirmando(false);
      setMotivo("");
    } catch (e) {
      setError(
        esAccionCancelada(e) ? "Cancelaste la verificación: el TOTP no se reseteó." : mensajeDeResetTotp(e),
      );
    } finally {
      enCurso.current = false;
      setEnviando(false);
    }
  }

  return (
    <div className="panel">
      <h2>TOTP del owner</h2>
      <p>Si el owner perdió el dispositivo con su código, podés borrar su TOTP para que configure uno nuevo.</p>
      <button type="button" disabled={confirmando || enviando} onClick={abrir}>
        Resetear TOTP
      </button>
      {confirmando && (
        <div role="alertdialog" aria-labelledby="titulo-reset-totp" className="confirmacion">
          <h3 id="titulo-reset-totp">Confirmar el reseteo del TOTP</h3>
          <p>
            Vas a borrar el TOTP de <strong>{identidad}</strong>. Se cierran todas sus sesiones y tiene que configurar un
            TOTP nuevo la próxima vez que ingrese.
          </p>
          <label className="campo">
            Motivo (queda en la auditoría)
            <textarea
              rows={3}
              value={motivo}
              disabled={enviando}
              onChange={(e) => setMotivo(e.target.value)}
              aria-invalid={motivo !== "" && errorMotivo !== null}
            />
          </label>
          {motivo !== "" && errorMotivo && <p role="alert">{errorMotivo}</p>}
          <div className="acciones">
            <button type="button" disabled={enviando || errorMotivo !== null} onClick={() => void confirmar()}>
              Confirmar reseteo
            </button>
            <button type="button" disabled={enviando} onClick={cancelar}>
              Cancelar
            </button>
          </div>
          {error && <p role="alert">{error}</p>}
        </div>
      )}
      {exito && <p role="status">{exito}</p>}
    </div>
  );
}
