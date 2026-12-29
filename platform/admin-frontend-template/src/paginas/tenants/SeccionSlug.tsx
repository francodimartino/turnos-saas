import { useState, type FormEvent } from "react";
import { cambiarSlugTenant } from "../../api/panel";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Tarjeta } from "../../compartido/ui/Tarjeta";

/** Días que el slug anterior sigue redirigiendo al nuevo (lo hace cumplir el backend). */
const DIAS_DE_REDIRECCION = 180;

/**
 * Mensaje propio de cada error del backend. No incluye el slug que se escribió ni el texto que manda el servidor:
 * el mensaje depende solo del código. Un código desconocido (o un fallo de red o un 500) usa el mensaje genérico.
 */
const MENSAJES_DE_ERROR: Readonly<Record<string, string>> = {
  slug_invalido: "La dirección web no es válida: usá solo minúsculas, números y guiones, entre 3 y 40 caracteres.",
  slug_reservado: "Esa dirección web está reservada por la plataforma: elegí otra.",
  slug_en_uso: "Esa dirección web ya la usa otro negocio, o es la anterior de otro negocio y todavía está vigente: elegí otra.",
  slug_sin_cambio: "El negocio ya tiene esa dirección web: escribí una distinta.",
  cambio_slug_concurrente: "Otro cambio de dirección web se cruzó con este. Revisá la dirección vigente en la ficha y volvé a intentar.",
  purga_en_curso: "No se puede cambiar la dirección web: el negocio está en proceso de purga.",
  transicion_invalida: "No se puede cambiar la dirección web en el estado actual del negocio.",
  tenant_no_encontrado: "El negocio ya no existe.",
};

const MENSAJE_GENERICO = "No se pudo cambiar la dirección web. Probá de nuevo en unos minutos.";

export function mensajeDeCambioSlug(e: unknown): string {
  return (e instanceof ErrorApi && MENSAJES_DE_ERROR[e.codigo]) || MENSAJE_GENERICO;
}

interface Props {
  tenantId: string;
  slugActual: string;
  alCambiar: () => void;
}

/**
 * Cambio del slug (la dirección pública `agendemos.ar/<slug>`) de un negocio. Pide confirmación explícita: el link
 * viejo deja de ser el principal pero sigue redirigiendo durante 180 días.
 */
export function SeccionSlug({ tenantId, slugActual, alCambiar }: Props) {
  const [nuevo, setNuevo] = useState("");
  const [confirmando, setConfirmando] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<{ anterior: string; nuevo: string } | null>(null);

  const reautenticar = useReautenticar();
  const candidato = nuevo.trim();

  function pedirConfirmacion(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setExito(null);
    setConfirmando(true);
  }

  async function confirmar() {
    if (enviando) return;
    setEnviando(true);
    setError(null);
    try {
      const r = await reautenticar(() => cambiarSlugTenant(tenantId, candidato));
      setExito({ anterior: r.slug_anterior, nuevo: r.slug_nuevo });
      setConfirmando(false);
      setNuevo("");
      alCambiar();
    } catch (e) {
      setError(
        esAccionCancelada(e)
          ? "Cancelaste la verificación: la dirección web no se cambió."
          : mensajeDeCambioSlug(e),
      );
    } finally {
      setEnviando(false);
    }
  }

  function cancelar() {
    setConfirmando(false);
    setError(null);
  }

  return (
    <Tarjeta titulo="Dirección web del negocio">
      <p>
        Es la dirección pública del negocio. Dirección vigente: <code>{slugActual}</code>
      </p>
      <form className="formulario" onSubmit={pedirConfirmacion}>
        <Campo
          etiqueta="Dirección web nueva"
          ayuda="Minúsculas, números y guiones, de 3 a 40 caracteres."
          value={nuevo}
          onChange={(e) => setNuevo(e.target.value)}
          autoComplete="off"
          disabled={confirmando}
        />
        <Boton type="submit" disabled={confirmando || candidato === ""}>
          Cambiar dirección web
        </Boton>
      </form>
      {confirmando && (
        <div role="alertdialog" aria-labelledby="titulo-slug" className="confirmacion">
          <h3 id="titulo-slug">Confirmar el cambio de dirección web</h3>
          <p>
            La dirección pasa de <code>{slugActual}</code> a <code>{candidato}</code>.
          </p>
          <p>
            El enlace viejo sigue funcionando: redirige al nuevo durante {DIAS_DE_REDIRECCION} días. Pasado ese plazo
            queda libre y deja de redirigir, así que conviene actualizar los enlaces y los códigos QR que ya se repartieron.
          </p>
          <div className="acciones">
            <Boton disabled={enviando} onClick={() => void confirmar()}>
              Confirmar cambio
            </Boton>
            <Boton variante="secundario" disabled={enviando} onClick={cancelar}>
              Cancelar
            </Boton>
          </div>
          {error && <p role="alert">{error}</p>}
        </div>
      )}
      {exito && (
        <p role="status">
          Dirección web cambiada a <code>{exito.nuevo}</code>. El enlace anterior (<code>{exito.anterior}</code>) sigue
          redirigiendo al nuevo durante {DIAS_DE_REDIRECCION} días.
        </p>
      )}
    </Tarjeta>
  );
}
