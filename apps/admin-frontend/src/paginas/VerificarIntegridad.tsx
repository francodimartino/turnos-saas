import { useState } from "react";
import { verificarCadenaPlataforma, verificarCadenaTenant, type VerificacionCadena } from "../api/panel";
import { Boton } from "../compartido/ui/Boton";
import { mensajeDeError } from "../compartido/useCarga";
import { horaBuenosAires } from "../formato";

/** Acción "Verificar integridad" de la cadena de auditoría: de un tenant o de la plataforma (`tenantId` ausente). */
export function VerificarIntegridad({ tenantId }: { tenantId?: string }) {
  const [trabajando, setTrabajando] = useState(false);
  const [resultado, setResultado] = useState<(VerificacionCadena & { hora: string }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  const registro = tenantId ? "Registro" : "Registro de la plataforma";

  async function verificar() {
    setTrabajando(true);
    setError(null);
    setResultado(null);
    try {
      const r = await (tenantId ? verificarCadenaTenant(tenantId) : verificarCadenaPlataforma());
      setResultado({ ...r, hora: horaBuenosAires() });
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo verificar la integridad"));
    } finally {
      setTrabajando(false);
    }
  }

  return (
    <div className="verificacion">
      <Boton variante={tenantId ? "primario" : "secundario"} onClick={() => void verificar()} disabled={trabajando}>
        {trabajando ? "Verificando…" : tenantId ? "Verificar integridad" : "Verificar integridad de la plataforma"}
      </Boton>
      {resultado &&
        (resultado.integra ? (
          <p role="status" className="resultado-bien">
            {registro} íntegro. Verificado hoy a las {resultado.hora}.
          </p>
        ) : (
          <p role="alert">
            El {registro.toLowerCase()} no coincide. Revisalo antes de seguir. La primera fila inválida es la número{" "}
            {resultado.fila_invalida_chain_seq ?? "desconocida"}
            {resultado.fila_invalida_id ? ` (id ${resultado.fila_invalida_id})` : ""}.
          </p>
        ))}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
