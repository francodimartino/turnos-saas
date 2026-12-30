import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../api/cliente";
import { crearCliente, modificarCliente, type Cliente } from "../../api/clientes";
import { Campo } from "../../compartido/Campo";
import type { CampoExtra } from "../../compartido/camposExtra";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { fallaAlGuardar, MENSAJE_NO_SE_GUARDO } from "./estadosClientes";
import { HojaCliente } from "./HojaCliente";
import { useFocoEnElError } from "./useFocoEnElError";

interface Props {
  /** `null`: alta manual. */
  inicial: Cliente | null;
  camposExtra: readonly CampoExtra[];
  /** Con la ficha tal como quedó guardada (el servidor normaliza teléfono y email). */
  alGuardar: (guardado?: Cliente) => void;
  alCancelar: () => void;
  /** Se llama al seguir el enlace al cliente que ya existía (para cerrar este formulario). */
  alVerExistente: () => void;
}

function enlaceExistente(id: string, alVer: () => void) {
  return (
    <p role="status">
      <Link to={`/clientes?cliente=${encodeURIComponent(id)}`} onClick={alVer} className="ui-enlace-suelto">
        Ver el cliente existente
      </Link>
    </p>
  );
}

const EMAIL_VALIDO = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const MENSAJE_EMAIL_INVALIDO = "Ingresá un email válido, por ejemplo nombre@dominio.com.";

function valorExtra(cliente: Cliente | null, clave: string): string {
  const v = cliente?.extra_data?.[clave];
  return v === undefined || v === null ? "" : String(v);
}

export function FormularioCliente({ inicial, camposExtra, alGuardar, alCancelar, alVerExistente }: Props) {
  const [telefono, setTelefono] = useState(inicial?.phone ?? "");
  const [nombre, setNombre] = useState(inicial?.name ?? "");
  const [email, setEmail] = useState(inicial?.email ?? "");
  // Solo lo que se tocó: el resto muestra lo guardado, aunque los campos lleguen después de abrir el formulario.
  const [extras, setExtras] = useState<Record<string, string>>({});
  const extraDe = (clave: string) => extras[clave] ?? valorExtra(inicial, clave);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [duplicado, setDuplicado] = useState<{
    campo: "phone" | "email";
    id: string;
  } | null>(null);
  const [enviando, setEnviando] = useState(false);
  const formulario = useFocoEnElError<HTMLFormElement>(errores);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setDuplicado(null);
    const campos: Record<string, string> = {};
    if (telefono.trim() === "") campos["phone"] = "Ingresá el teléfono del cliente";
    if (nombre.trim() === "") campos["name"] = "Ingresá el nombre del cliente";
    if (email.trim() !== "" && !EMAIL_VALIDO.test(email.trim())) campos["email"] = MENSAJE_EMAIL_INVALIDO;
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      return;
    }
    const extra: Record<string, string> = {};
    for (const c of camposExtra) {
      const valor = extraDe(c.key).trim();
      if (valor !== "") extra[c.key] = valor;
    }
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      if (inicial) {
        const cambios: Parameters<typeof modificarCliente>[1] = {};
        if (telefono.trim() !== (inicial.phone ?? "")) cambios.phone = telefono.trim();
        if (nombre.trim() !== (inicial.name ?? "")) cambios.name = nombre.trim();
        if (email.trim() !== (inicial.email ?? "")) cambios.email = email.trim() === "" ? null : email.trim();
        // Campo por campo: el orden de las claves o una que ya no está configurada no son un cambio.
        if (camposExtra.some((c) => extraDe(c.key).trim() !== valorExtra(inicial, c.key).trim())) cambios.extra_data = extra;
        if (Object.keys(cambios).length > 0) {
          alGuardar(await modificarCliente(inicial.id, cambios));
          return;
        }
      } else {
        await crearCliente({
          phone: telefono.trim(),
          name: nombre.trim(),
          extra_data: extra,
          ...(email.trim() !== "" ? { email: email.trim() } : {}),
        });
      }
      alGuardar();
    } catch (err) {
      if (err instanceof ErrorApi && err.codigo === "cliente_duplicado") {
        const id = err.detalle["cliente_id"];
        if (typeof id === "string" && id !== "") setDuplicado({ campo: "phone", id });
        setErrores({
          campos: { phone: "Ya existe un cliente con ese teléfono." },
          general: null,
        });
      } else if (err instanceof ErrorApi && err.codigo === "cliente_existente") {
        const id = err.detalle["cliente_id"];
        if (typeof id === "string" && id !== "") setDuplicado({ campo: "email", id });
        setErrores({
          campos: { email: "Ya existe un cliente con ese email." },
          general: null,
        });
      } else if (err instanceof ErrorApi && err.codigo === "email_invalido") {
        setErrores({
          campos: { email: MENSAJE_EMAIL_INVALIDO },
          general: null,
        });
      } else if (err instanceof ErrorApi && err.codigo === "telefono_invalido") {
        setErrores({ campos: { phone: err.message }, general: null });
      } else if (err instanceof ErrorApi && err.codigo === "nombre_invalido") {
        setErrores({ campos: { name: err.message }, general: null });
      } else {
        setErrores(fallaAlGuardar(err) ? { campos: {}, general: MENSAJE_NO_SE_GUARDO } : erroresDeApi(err));
      }
      setEnviando(false);
    }
  }

  const titulo = inicial ? "Editar cliente" : "Nuevo cliente";
  return (
    <HojaCliente titulo={titulo} textoCerrar="Cancelar" alCerrar={alCancelar} bloqueada={enviando}>
      <form
        className="clientes-formulario"
      ref={formulario}
        aria-label={titulo}
        onSubmit={(e) => void enviar(e)}
        noValidate
      >
        <Campo
          etiqueta="Teléfono"
          ayuda="Con o sin +54: por ejemplo 11 5555-1234 o +5491155551234."
          error={errores.campos["phone"]}
        >
          {(a) => (
            <input {...a} type="tel" value={telefono} maxLength={64} onChange={(e) => setTelefono(e.target.value)} />
          )}
        </Campo>
        {duplicado?.campo === "phone" && enlaceExistente(duplicado.id, alVerExistente)}
        <Campo
          etiqueta="Email"
          ayuda="Opcional. Sirve para reconocer a la persona si reserva por la web."
          error={errores.campos["email"]}
        >
          {(a) => <input {...a} type="email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />}
        </Campo>
        {duplicado?.campo === "email" && enlaceExistente(duplicado.id, alVerExistente)}
        <Campo etiqueta="Nombre" error={errores.campos["name"]}>
          {(a) => <input {...a} value={nombre} maxLength={200} onChange={(e) => setNombre(e.target.value)} />}
        </Campo>
        {camposExtra.map((c) => (
          <Campo key={c.key} etiqueta={c.label}>
            {(a) => (
              <input
                {...a}
                value={extraDe(c.key)}
                maxLength={500}
                onChange={(e) => setExtras((x) => ({ ...x, [c.key]: e.target.value }))}
              />
            )}
          </Campo>
        ))}
        {errores.general && <p role="alert">{errores.general}</p>}
        <button type="submit" className="clientes-primario" disabled={enviando}>
          {enviando ? "Guardando…" : "Guardar"}
        </button>
      </form>
    </HojaCliente>
  );
}
