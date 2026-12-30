import { useCallback, useRef, useState, type FormEvent } from "react";
import { ErrorApi } from "../../api/cliente";
import { guardarFacturacion, obtenerFacturacion, type Facturacion } from "../../api/panel";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import { Tarjeta } from "../../compartido/ui/Tarjeta";
import { mensajeDeError, useCarga } from "../../compartido/useCarga";

/** Estado de pago manual: `paid_until` y `billing_notes`. Vaciar un campo lo borra. */
export function SeccionFacturacion({ tenantId }: { tenantId: string }) {
  const cargar = useCallback(() => obtenerFacturacion(tenantId), [tenantId]);
  const { carga, recargar } = useCarga(cargar);
  return (
    <Tarjeta titulo="Facturación">
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />
      ) : (
        <FormularioFacturacion tenantId={tenantId} inicial={carga.datos} />
      )}
    </Tarjeta>
  );
}

type CampoConError = "fecha" | "notas" | null;

/** A qué campo corresponde un error de validación del backend; `null` si es del pedido entero. */
function campoDelError(e: unknown): CampoConError {
  if (!(e instanceof ErrorApi)) return null;
  if (/paid_until/.test(e.message)) return "fecha";
  return /billing_notes/.test(e.message) ? "notas" : null;
}

function FormularioFacturacion({ tenantId, inicial }: { tenantId: string; inicial: Facturacion }) {
  const [pagadoHasta, setPagadoHasta] = useState(inicial.paid_until ?? "");
  const [notas, setNotas] = useState(inicial.billing_notes ?? "");
  const [error, setError] = useState<{ campo: CampoConError; texto: string } | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const fecha = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);

  async function guardar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setAviso(null);
    setOcupado(true);
    try {
      const r = await guardarFacturacion(tenantId, {
        paid_until: pagadoHasta || null,
        billing_notes: notas.trim() || null,
      });
      setPagadoHasta(r.paid_until ?? "");
      setNotas(r.billing_notes ?? "");
      setAviso("Facturación guardada.");
    } catch (err) {
      const campo = campoDelError(err);
      setError({ campo, texto: mensajeDeError(err) });
      if (campo === "fecha") fecha.current?.focus();
      if (campo === "notas") area.current?.focus();
    } finally {
      setOcupado(false);
    }
  }

  return (
    <form onSubmit={(e) => void guardar(e)} noValidate>
      <Campo
        ref={fecha}
        etiqueta="Pagado hasta"
        type="date"
        value={pagadoHasta}
        error={error?.campo === "fecha" ? error.texto : undefined}
        onChange={(e) => setPagadoHasta(e.target.value)}
      />
      <Etiquetado etiqueta="Notas de facturación" error={error?.campo === "notas" ? error.texto : undefined}>
        {(atributos) => (
          <textarea {...atributos} ref={area} className="ui-control" rows={3} value={notas} onChange={(e) => setNotas(e.target.value)} />
        )}
      </Etiquetado>
      <Boton type="submit" disabled={ocupado}>
        {ocupado ? "Guardando…" : "Guardar facturación"}
      </Boton>
      {aviso && <p role="status">{aviso}</p>}
      {error && error.campo === null && <p role="alert">{error.texto}</p>}
    </form>
  );
}
