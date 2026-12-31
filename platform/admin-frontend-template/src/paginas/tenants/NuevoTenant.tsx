import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../api/cliente";
import { crearTenant } from "../../api/panel";
import { mensajeDeError } from "../../compartido/mensajesDeError";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import "./alta.css";

interface Creado {
  tenantId: string;
  /** `"ok"` o `"invite_pendiente"` (el contrato lo publica como string). */
  estado: string;
  /** La cuenta del email ya estaba confirmada: se le sumó el negocio, sin invitación nueva. */
  cuentaExistente: boolean;
  /** A quién se le mandó la invitación; solo se muestra en la confirmación. */
  email: string;
}

const EMAIL_INVALIDO = "Revisá el email.";

/** El error que corresponde a un campo, para mostrarlo pegado a él. */
function errorDeCampo(e: unknown): { slug?: string; email?: string } | null {
  if (!(e instanceof ErrorApi)) return null;
  if (e.codigo === "slug_en_uso") return { slug: "Esa dirección ya está en uso." };
  if (e.codigo === "slug_reservado" || e.codigo === "slug_invalido") return { slug: mensajeDeError(e) };
  if (e.codigo === "datos_invalidos" && e.message.includes("owner_email")) return { email: EMAIL_INVALIDO };
  return null;
}

/**
 * Alta de tenant con nombre y email del owner (se le manda la invitación). El email solo se vuelve a mostrar en la
 * confirmación de que la invitación salió; el nombre del owner, no.
 */
export function NuevoTenant() {
  const [nombre, setNombre] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerNombre, setOwnerNombre] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [errores, setErrores] = useState<{ slug?: string | undefined; email?: string | undefined }>({});
  const formulario = useRef<HTMLFormElement>(null);
  const [enviando, setEnviando] = useState(false);
  const [creado, setCreado] = useState<Creado | null>(null);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setErrores({});
    setEnviando(true);
    try {
      const r = await crearTenant({
        name: nombre.trim(),
        slug: slug.trim(),
        owner_email: email.trim(),
        owner_nombre: ownerNombre.trim(),
      });
      setCreado({ tenantId: r.tenant_id, estado: r.estado_invitacion, cuentaExistente: r.cuenta_existente, email: email.trim() });
      setEmail("");
      setOwnerNombre("");
    } catch (err) {
      const delCampo = errorDeCampo(err);
      if (delCampo) {
        setErrores(delCampo);
        formulario.current?.querySelector<HTMLInputElement>(delCampo.slug ? '[name="slug"]' : '[name="email"]')?.focus();
      } else setError(mensajeDeError(err, "No se pudo crear el negocio"));
    } finally {
      setEnviando(false);
    }
  }

  /** El email mal escrito se avisa en el campo, sin el globo del navegador. */
  function emailInvalido(e: FormEvent<HTMLInputElement>) {
    e.preventDefault();
    setErrores((previos) => ({ ...previos, email: EMAIL_INVALIDO }));
    // Si hay un campo anterior sin completar, el navegador ya lleva el foco a ese.
    const primero = Array.from(formulario.current?.querySelectorAll("input") ?? []).find((i) => !i.validity.valid);
    if (primero === e.currentTarget) e.currentTarget.focus();
  }

  if (creado) {
    return (
      <section className="alta-negocio">
        <h1>Negocio creado</h1>
        {creado.cuentaExistente ? (
          <p role="status">
            El negocio se creó. El email del dueño ya tenía cuenta: se le sumó este negocio, sin invitación nueva. Entra con la cuenta que
            ya tiene y se le avisa por email.
          </p>
        ) : creado.estado === "ok" ? (
          <p role="status">Listo. Le mandamos la invitación a {creado.email}.</p>
        ) : (
          <p role="alert">
            El negocio se creó, pero la invitación al dueño no se pudo enviar. El email quedó guardado: reenviá la
            invitación desde la ficha del negocio.
          </p>
        )}
        <Link to={`/tenants/${creado.tenantId}`} className="ui-boton ui-boton-primario">
          Ir a la ficha del negocio
        </Link>
      </section>
    );
  }

  return (
    <section className="alta-negocio">
      <Link to="/tenants" className="ui-enlace-suelto">
        ‹ Negocios
      </Link>
      <h1>Nuevo negocio</h1>
      <form ref={formulario} onSubmit={(e) => void enviar(e)}>
        <div className="formulario alta-campos">
          <Campo etiqueta="Nombre del negocio" required maxLength={200} value={nombre} onChange={(e) => setNombre(e.target.value)} />
          <Etiquetado etiqueta="Dirección web" ayuda="Minúsculas, números y guiones, de 3 a 40 caracteres. No se puede repetir." error={errores.slug}>
            {(atributos) => (
              <span className="alta-direccion">
                <span aria-hidden="true">agendemos.ar/</span>
                <input
                  {...atributos}
                  name="slug"
                  className="ui-control"
                  required
                  minLength={3}
                  maxLength={40}
                  pattern="[a-z0-9]+(-[a-z0-9]+)*"
                  autoCapitalize="none"
                  value={slug}
                  onChange={(e) => {
                    setSlug(e.target.value);
                    setErrores((previos) => ({ ...previos, slug: undefined }));
                  }}
                />
              </span>
            )}
          </Etiquetado>
          <Campo
            etiqueta="Nombre del dueño"
            required
            maxLength={120}
            autoComplete="off"
            value={ownerNombre}
            onChange={(e) => setOwnerNombre(e.target.value)}
          />
          <Campo
            etiqueta="Email del dueño"
            ayuda="Recibe la invitación para entrar al panel del negocio. Si el email tiene una cuenta ya confirmada, se le suma el negocio sin invitación nueva."
            error={errores.email}
            name="email"
            type="email"
            required
            maxLength={254}
            autoComplete="off"
            value={email}
            onInvalid={emailInvalido}
            onChange={(e) => {
              setEmail(e.target.value);
              setErrores((previos) => ({ ...previos, email: undefined }));
            }}
          />
        </div>
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" className="alta-enviar" disabled={enviando}>
          {enviando ? "Mandando…" : "Dar de alta e invitar"}
        </Boton>
      </form>
    </section>
  );
}
