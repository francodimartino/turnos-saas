import { useEffect, useRef, useState, type FormEvent } from "react";
import { cambiarSlugTenant } from "../../api/panel";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { Hoja } from "../../compartido/Hoja";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";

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

/** Errores de lo escrito: se muestran en el campo. El resto queda en la hoja de confirmación. */
const DEL_CAMPO = ["slug_invalido", "slug_reservado", "slug_en_uso", "slug_sin_cambio"];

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
  const campo = useRef<HTMLInputElement>(null);
  const [errorDeCampo, setErrorDeCampo] = useState<string | null>(null);
  const candidato = nuevo.trim();

  // Corre después de que la hoja devuelve el foco al botón: el foco queda en el campo con el error.
  useEffect(() => {
    if (errorDeCampo !== null) campo.current?.focus();
  }, [errorDeCampo]);

  function pedirConfirmacion(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setErrorDeCampo(null);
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
      if (e instanceof ErrorApi && DEL_CAMPO.includes(e.codigo)) {
        setErrorDeCampo(mensajeDeCambioSlug(e));
        setConfirmando(false);
      } else {
        setError(
          esAccionCancelada(e)
            ? "Cancelaste la verificación: la dirección web no se cambió."
            : mensajeDeCambioSlug(e),
        );
      }
    } finally {
      setEnviando(false);
    }
  }

  function cancelar() {
    setConfirmando(false);
    setError(null);
  }

  return (
    <div>
      <form onSubmit={pedirConfirmacion} noValidate>
        <Campo
          ref={campo}
          etiqueta="Dirección web nueva"
          ayuda="Minúsculas, números y guiones, de 3 a 40 caracteres."
          value={nuevo}
          error={errorDeCampo ?? undefined}
          onChange={(e) => {
            setNuevo(e.target.value);
            setErrorDeCampo(null);
          }}
          autoComplete="off"
        />
        <Boton type="submit" variante="secundario" disabled={candidato === ""}>
          Cambiar dirección web
        </Boton>
      </form>
      {confirmando && (
        <Hoja titulo="¿Cambiar la dirección?" ocupada={enviando} alCerrar={cancelar}>
          <p>
            La dirección pasa de <code>{slugActual}</code> a <code>{candidato}</code>.
          </p>
          <p>
            El enlace anterior sigue andando: redirige al nuevo durante {DIAS_DE_REDIRECCION} días. Pasado ese plazo queda libre
            y deja de redirigir, así que conviene actualizar los enlaces y los códigos QR que ya se repartieron.
          </p>
          <div className="hoja-botones">
            <Boton disabled={enviando} onClick={() => void confirmar()}>
              {enviando ? "Confirmando…" : "Sí, cambiar"}
            </Boton>
            <Boton variante="secundario" disabled={enviando} onClick={cancelar}>
              Volver
            </Boton>
          </div>
          {error && <p role="alert">{error}</p>}
        </Hoja>
      )}
      {exito && (
        <p role="status">
          Dirección web cambiada a <code>{exito.nuevo}</code>. El enlace anterior (<code>{exito.anterior}</code>) sigue
          redirigiendo al nuevo durante {DIAS_DE_REDIRECCION} días.
        </p>
      )}
    </div>
  );
}
