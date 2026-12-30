import { useCallback, useRef, useState } from "react";
import { listarOwners, MOTIVO_MAXIMO, resetearTotpOwner, type Owner } from "../../api/panel";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { largoDelMotivo } from "../../compartido/motivo";
import { Hoja } from "../../compartido/Hoja";
import { Boton } from "../../compartido/ui/Boton";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import { useCarga } from "../../compartido/useCarga";

/** Mensaje propio de cada error del backend; no refleja el motivo escrito ni el texto que manda el servidor. */
const MENSAJES_DE_ERROR: Readonly<Record<string, string>> = {
  motivo_invalido: "El motivo no es válido: tiene que tener entre 1 y 500 caracteres.",
  owner_sin_cuenta: "El dueño todavía no tiene cuenta: no hay un código de verificación para restablecer.",
  usuario_no_es_owner: "Ese usuario no es dueño de este negocio.",
  tenant_no_encontrado: "El negocio ya no existe.",
  auth_no_disponible:
    "No se pudo contactar al servicio de autenticación. El restablecimiento puede haber quedado parcial (sesiones del dueño ya cerradas o parte de los factores borrados): volvé a intentarlo hasta que termine bien.",
  sesiones_no_cerradas:
    "No se pudieron cerrar las sesiones del dueño y todavía no se tocó su código de verificación. Volvé a intentarlo.",
  sesiones_no_cerradas_tras_borrar:
    "El código de verificación del dueño ya se borró, pero no se pudieron cerrar todas sus sesiones. Volvé a intentarlo para completar el cierre.",
};

const MENSAJE_GENERICO = "No se pudo restablecer el código de verificación. El resultado puede ser parcial: volvé a intentarlo en unos minutos.";

export function mensajeDeResetTotp(e: unknown): string {
  return (e instanceof ErrorApi && MENSAJES_DE_ERROR[e.codigo]) || MENSAJE_GENERICO;
}

/** Aviso posterior al reset: el backend informa solo cuántos negocios más tiene la cuenta, nunca cuáles. */
function alcanceDe(otrosNegocios: number): string {
  if (otrosNegocios <= 0) return "";
  const cuantos = otrosNegocios === 1 ? "1 negocio más" : `${otrosNegocios} negocios más`;
  return ` La cuenta también está en ${cuantos}: el restablecimiento vale también ahí.`;
}

function identidadDe(owner: Owner): string {
  return [owner.nombre, owner.email].filter((x) => x && x.trim() !== "").join(" · ") || "este dueño";
}

function ResetDeUnOwner({ tenantId, owner }: { tenantId: string; owner: Owner }) {
  const [confirmando, setConfirmando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const enCurso = useRef(false);
  const reautenticar = useReautenticar();

  const identidad = identidadDe(owner);
  const limpio = motivo.trim();
  const errorMotivo =
    limpio === ""
      ? "Escribí el motivo del restablecimiento."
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
      const r = await reautenticar(() => resetearTotpOwner(tenantId, owner.usuario_id, limpio));
      setExito(
        `Código de verificación de ${identidad} restablecido. Se borraron ${r.factores_eliminados} factor(es) y se cerraron ${r.sesiones_cerradas} sesión(es); al volver a ingresar va a tener que configurar un código nuevo.${alcanceDe(r.otros_negocios)}`,
      );
      setConfirmando(false);
      setMotivo("");
    } catch (e) {
      setError(esAccionCancelada(e) ? "Cancelaste la verificación: el código de verificación no se restableció." : mensajeDeResetTotp(e));
    } finally {
      enCurso.current = false;
      setEnviando(false);
    }
  }

  return (
    <li>
      <p>
        <strong>{identidad}</strong>
      </p>
      {owner.tiene_cuenta ? (
        <Boton variante="secundario" disabled={enviando} onClick={abrir}>
          Reiniciar segundo factor
        </Boton>
      ) : (
        <p>Todavía no tiene cuenta: no hay segundo factor para reiniciar.</p>
      )}
      {confirmando && (
        <Hoja titulo="¿Reiniciar el segundo factor?" ocupada={enviando} alCerrar={cancelar}>
          <p>
            <strong>{identidad}</strong> va a tener que configurarlo de nuevo la próxima vez que ingrese. Se cierran todas sus
            sesiones.
          </p>
          <p>
            El reinicio vale para la cuenta entera, no solo para este negocio: si la cuenta se usa en otros negocios, también los alcanza.
          </p>
          <Etiquetado etiqueta="Motivo (queda en la auditoría)" error={motivo !== "" && errorMotivo ? errorMotivo : undefined}>
            {(atributos) => (
              <textarea
                {...atributos}
                className="ui-control"
                rows={3}
                value={motivo}
                disabled={enviando}
                onChange={(e) => setMotivo(e.target.value)}
              />
            )}
          </Etiquetado>
          <div className="hoja-botones">
            <Boton disabled={enviando || errorMotivo !== null} onClick={() => void confirmar()}>
              {enviando ? "Confirmando…" : "Sí, reiniciar"}
            </Boton>
            <Boton variante="secundario" disabled={enviando} onClick={cancelar}>
              Volver
            </Boton>
          </div>
          {error && <p role="alert">{error}</p>}
        </Hoja>
      )}
      {exito && <p role="status">{exito}</p>}
    </li>
  );
}

/**
 * Reset del TOTP de los owners del negocio (cuando perdieron el dispositivo). Un negocio puede tener varios owners:
 * cada uno tiene su botón, y cada reseteo pide confirmación explícita con el owner a la vista y un motivo; si hace
 * falta, el código TOTP del admin lo pide el diálogo de reautenticación común.
 */
export function SeccionResetTotp({ tenantId }: { tenantId: string }) {
  const cargar = useCallback(() => listarOwners(tenantId), [tenantId]);
  const { carga, recargar } = useCarga(cargar);

  return (
    <div>
      <h3>Segundo factor</h3>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje="No se pudo leer la lista de dueños." alReintentar={recargar} />
      ) : carga.datos.length === 0 ? (
        <p>El negocio no tiene dueños.</p>
      ) : (
        <>
          <p>Si un dueño perdió el teléfono con su app de verificación, se reinicia para que configure una nueva.</p>
          <ul className="filas">
            {carga.datos.map((o) => (
              <ResetDeUnOwner key={o.usuario_id} tenantId={tenantId} owner={o} />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
