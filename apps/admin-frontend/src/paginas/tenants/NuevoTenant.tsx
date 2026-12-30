import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { crearTenant } from "../../api/panel";
import { mensajeDeError } from "../../compartido/mensajesDeError";

interface Creado {
  tenantId: string;
  /** `"ok"` o `"invite_pendiente"` (el contrato lo publica como string). */
  estado: string;
  /** El email ya tenía cuenta: se le sumó el negocio, sin invitación nueva. */
  cuentaExistente: boolean;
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
      setCreado({ tenantId: r.tenant_id, estado: r.estado_invitacion, cuentaExistente: r.cuenta_existente });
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
        {creado.cuentaExistente ? (
          <p role="status">
            El negocio se creó. El email del dueño ya tenía cuenta: se le sumó este negocio, sin invitación nueva. Entra con la cuenta que
            ya tiene y se le avisa por email.
          </p>
        ) : creado.estado === "ok" ? (
          <p role="status">El negocio se creó y la invitación al dueño fue enviada.</p>
        ) : (
          <p role="alert">
            El negocio se creó, pero la invitación al dueño no se pudo enviar. El email quedó guardado: reenviá la
            invitación desde la ficha del negocio.
          </p>
        )}
        <Link to={`/tenants/${creado.tenantId}`}>Ir a la ficha del negocio</Link>
      </section>
    );
  }

  return (
    <section>
      <h1>Nuevo negocio</h1>
      <form className="formulario" onSubmit={(e) => void enviar(e)}>
        <label className="campo">
          Nombre del negocio
          <input required maxLength={200} value={nombre} onChange={(e) => setNombre(e.target.value)} />
        </label>
        <label className="campo">
          Dirección web
          <input
            required
            minLength={3}
            maxLength={40}
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
          />
          <span className="ayuda">Minúsculas, números y guiones, de 3 a 40 caracteres. No se puede repetir.</span>
        </label>
        <label className="campo">
          Nombre del dueño
          <input
            required
            maxLength={120}
            autoComplete="off"
            value={ownerNombre}
            onChange={(e) => setOwnerNombre(e.target.value)}
          />
        </label>
        <label className="campo">
          Email del dueño
          <input
            type="email"
            required
            maxLength={254}
            autoComplete="off"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <span className="ayuda">
            Recibe la invitación para entrar al panel del negocio. Si el email ya tiene cuenta, se le suma el negocio sin invitación nueva.
          </span>
        </label>
        {error && <p role="alert">{error}</p>}
        <div className="acciones">
          <button type="submit" disabled={enviando}>
            Crear negocio
          </button>
          <Link to="/tenants">Cancelar</Link>
        </div>
      </form>
    </section>
  );
}
