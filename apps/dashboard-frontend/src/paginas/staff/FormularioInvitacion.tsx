import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Permiso } from "../../api/generado/permisos";
import { invitarStaff, listarStaff } from "../../api/staff";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { useSinSaber } from "../../compartido/useSinSaber";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { SelectorPermisos } from "./SelectorPermisos";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PERMISOS_INICIALES: Permiso[] = ["view_bookings"];

interface Props {
  /** El alta salió bien: se avisa aunque el formulario ya esté cerrado. */
  alInvitar: (creado: boolean) => void;
  /** Sale del formulario después de un alta, solo si sigue abierto. */
  alTerminar: () => void;
  /** No se sabe si la invitación salió: hay que volver a pedir el equipo. */
  alDudar: () => void;
  alVolver: () => void;
}

export function FormularioInvitacion({ alInvitar, alTerminar, alDudar, alVolver }: Props) {
  const [nombre, setNombre] = useState("");
  const [email, setEmail] = useState("");
  const [permisos, setPermisos] = useState<Permiso[]>(PERMISOS_INICIALES);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);
  const reautenticar = useReautenticar();
  const [formulario, enfocar] = useFocoEnError<HTMLFormElement>();
  // Una respuesta que llega con el formulario ya cerrado no mueve nada en la pantalla.
  const abierto = useRef(true);
  useEffect(() => {
    abierto.current = true;
    return () => {
      abierto.current = false;
    };
  }, []);

  const hayCambios =
    nombre.trim() !== "" || email.trim() !== "" || [...permisos].sort().join() !== PERMISOS_INICIALES.join();

  const duda = useSinSaber();
  const verElEquipo = () => {
    alDudar();
    alTerminar();
  };

  async function enviar(e: FormEvent) {
    e.preventDefault();
    const campos: Record<string, string> = {};
    if (nombre.trim() === "") campos["nombre"] = "Ingresá el nombre completo de la persona";
    if (!EMAIL.test(email.trim())) campos["email"] = "Ingresá un email válido";
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      enfocar();
      return;
    }
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      const r = await reautenticar(() => invitarStaff(email.trim(), nombre.trim(), permisos));
      alInvitar(r.creado);
      if (abierto.current) alTerminar();
    } catch (err) {
      setEnviando(false);
      if (esAccionCancelada(err)) {
        enfocar('button[type="submit"]');
        return;
      }
      // El 422 `nombre_invalido` no nombra el campo: se muestra junto al campo del nombre.
      const nombreInvalido = err instanceof ErrorApi && err.codigo === "nombre_invalido";
      // Sin email configurado, probar de nuevo no sirve: se muestra lo que dice el servidor.
      const sinEmail = err instanceof ErrorApi && err.codigo === "invitaciones_no_configuradas";
      if (nombreInvalido) setErrores({ campos: { nombre: err.message }, general: null });
      else if (sinEmail) setErrores({ campos: {}, general: err.message });
      else if (duda.preguntar(err, listarStaff, verElEquipo)) return;
      else setErrores(erroresDeApi(err));
      enfocar();
    }
  }

  return (
    <FormularioDeSeccion seccion="Equipo" titulo="Invitar a una persona" alVolver={alVolver}>
      <AvisoDeCambios hayCambios={hayCambios} />
      <form ref={formulario} aria-label="Invitar a una persona" onSubmit={(e) => void enviar(e)} noValidate>
        <fieldset className="ajustes-tarjeta" disabled={enviando}>
          <Campo etiqueta="Nombre completo" error={errores.campos["nombre"]}>
            {(a) => <input {...a} value={nombre} maxLength={120} onChange={(e) => setNombre(e.target.value)} />}
          </Campo>
          <Campo etiqueta="Email de la persona" error={errores.campos["email"]}>
            {(a) => <input {...a} type="email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />}
          </Campo>
        </fieldset>
        <fieldset className="ajustes-tarjeta" disabled={enviando}>
          <div role="group" aria-label="Permisos">
            <h2>Permisos</h2>
            <SelectorPermisos seleccion={permisos} alCambiar={setPermisos} />
          </div>
        </fieldset>
        {errores.general && (
          <p data-resultado tabIndex={-1} role="alert" className="lista-error">
            {errores.general}
          </p>
        )}
        <button type="submit" className="ajustes-guardar" disabled={enviando}>
          {enviando ? "Mandando…" : "Enviar invitación"}
        </button>
      </form>
      {duda.hoja}
    </FormularioDeSeccion>
  );
}
