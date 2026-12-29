import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { crearTenant } from "../../api/panel";
import { mensajeDeError } from "../../compartido/mensajesDeError";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";

interface Creado {
  tenantId: string;
  /** `"ok"` o `"invite_pendiente"` (el contrato lo publica como string). */
  estado: string;
}

/** Alta de tenant con nombre y email del owner (se le manda la invitación). Ninguno se vuelve a mostrar acá. */
export function NuevoTenant() {
  const [nombre, setNombre] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerNombre, setOwnerNombre] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [creado, setCreado] = useState<Creado | null>(null);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setEnviando(true);
    try {
      const r = await crearTenant({
        name: nombre.trim(),
        slug: slug.trim(),
        owner_email: email.trim(),
        owner_nombre: ownerNombre.trim(),
      });
      setCreado({ tenantId: r.tenant_id, estado: r.estado_invitacion });
      setEmail("");
      setOwnerNombre("");
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo crear el negocio"));
    } finally {
      setEnviando(false);
    }
  }

  if (creado) {
    return (
      <section>
        <h1>Negocio creado</h1>
        {creado.estado === "ok" ? (
          <p role="status">El negocio se creó y la invitación al dueño fue enviada.</p>
        ) : (
          <p role="alert">
            El negocio se creó, pero la invitación al dueño no se pudo enviar. El email quedó guardado: reenviá la
            invitación desde la ficha del negocio.
          </p>
        )}
        <Link className="ui-boton ui-boton-primario" to={`/tenants/${creado.tenantId}`}>Ir a la ficha del negocio</Link>
      </section>
    );
  }

  return (
    <section>
      <h1>Nuevo negocio</h1>
      <form className="ui-tarjeta formulario panel" onSubmit={(e) => void enviar(e)}>
        <Campo etiqueta="Nombre del negocio" required maxLength={200} value={nombre} onChange={(e) => setNombre(e.target.value)} />
        <Campo
          etiqueta="Dirección web"
          ayuda="Minúsculas, números y guiones, de 3 a 40 caracteres. No se puede repetir."
          required
          minLength={3}
          maxLength={40}
          pattern="[a-z0-9]+(-[a-z0-9]+)*"
          value={slug}
          onChange={(e) => setSlug(e.target.value)}
        />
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
          ayuda="Recibe la invitación para entrar al panel del negocio."
          type="email"
          required
          maxLength={254}
          autoComplete="off"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        {error && <p role="alert">{error}</p>}
        <div className="acciones">
          <Boton type="submit" disabled={enviando}>
            Crear negocio
          </Boton>
          <Link className="ui-boton ui-boton-secundario" to="/tenants">
            Cancelar
          </Link>
        </div>
      </form>
    </section>
  );
}
