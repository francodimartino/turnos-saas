import { useRef, useState, type FormEvent } from "react";
import type { Permiso } from "../../api/generado/permisos";
import { cambiarOwner, cambiarPermisos, desactivarStaff, listarStaff, reactivarStaff, type MiembroStaff } from "../../api/staff";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { erroresDeApi } from "../../compartido/errores";
import { formatearFechaHora } from "../../compartido/formato";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useSinSaber } from "../../compartido/useSinSaber";
import { esPermisoConocido, etiquetaDePermiso } from "./catalogoPermisos";
import { HojaDesactivar } from "./HojaDesactivar";
import { SelectorPermisos } from "./SelectorPermisos";

const clavesDe = (m: MiembroStaff) => m.permission_keys.filter(esPermisoConocido).sort();

interface Props {
  miembro: MiembroStaff;
  /** Cómo se nombra a la persona: su nombre, o su email si todavía no tiene cuenta. */
  nombre: string;
  soyOwner: boolean;
  /** Algo se guardó: qué cambió en la persona. */
  alCambiar: (cambio: Partial<MiembroStaff>) => void;
  alVolver: () => void;
}

interface Resultado {
  esError: boolean;
  texto: string;
}

export function FichaDePersona({ miembro, nombre, soyOwner, alCambiar, alVolver }: Props) {
  const reautenticar = useReautenticar();
  const delServidor = clavesDe(miembro).join();
  // Lo último guardado; si el servidor trae otra cosa (p. ej. al reactivar se vuelve sin permisos), manda el servidor.
  const [visto, setVisto] = useState(delServidor);
  const [base, setBase] = useState<Permiso[]>(() => clavesDe(miembro));
  const [seleccion, setSeleccion] = useState<Permiso[]>(base);
  if (visto !== delServidor) {
    setVisto(delServidor);
    setBase(clavesDe(miembro));
    setSeleccion(clavesDe(miembro));
  }
  const [enCurso, setEnCurso] = useState<"permisos" | "accion" | null>(null);
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [desactivando, setDesactivando] = useState(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();
  const duda = useSinSaber();
  const leida = useRef<MiembroStaff | undefined>(undefined);

  async function releer() {
    leida.current = (await listarStaff()).staff.find((m) => m.id === miembro.id);
  }

  /** La ficha queda con lo que hay guardado. */
  function verComoQuedo() {
    const m = leida.current;
    if (m) {
      setBase(clavesDe(m));
      setSeleccion(clavesDe(m));
    }
    alCambiar(m ?? {});
    enfocar("h2");
  }

  const edita = soyOwner && !miembro.is_owner;
  const puedeTocar = !miembro.is_owner || soyOwner;
  const hayCambios = edita && [...seleccion].sort().join() !== [...base].sort().join();
  const retirados = miembro.permission_keys.filter((k) => !esPermisoConocido(k));

  /** Hacer owner, dar de baja a un owner y las demás escaladas piden un código TOTP reciente. */
  async function ejecutar(accion: () => Promise<unknown>, exito: string, origen: string, cambio: Partial<MiembroStaff>) {
    setResultado(null);
    setEnCurso(origen === "[data-permisos]" ? "permisos" : "accion");
    try {
      await reautenticar(accion);
    } catch (e) {
      setEnCurso(null);
      // Cancelar el código no es un error: no se guardó nada.
      if (esAccionCancelada(e)) enfocar(origen);
      else if (!duda.preguntar(e, releer, verComoQuedo)) {
        // Un 409 `ultimo_owner` trae su propio mensaje: explica qué hacer antes.
        setResultado({ esError: true, texto: erroresDeApi(e).general ?? "No se pudo completar la operación" });
        enfocar("[data-resultado]");
      }
      return false;
    }
    setEnCurso(null);
    setResultado({ esError: false, texto: exito });
    enfocar("[data-resultado]");
    alCambiar(cambio);
    return true;
  }

  async function guardar(e: FormEvent) {
    e.preventDefault();
    const enviados = seleccion;
    const cambio = { permission_keys: enviados };
    if (await ejecutar(() => cambiarPermisos(miembro.id, enviados), "Guardado", "[data-permisos]", cambio)) setBase(enviados);
  }

  async function desactivar(dejaDeAtender: boolean) {
    try {
      await reautenticar(() => desactivarStaff(miembro.id, dejaDeAtender));
    } catch (e) {
      const cancelada = esAccionCancelada(e);
      if (!cancelada && !duda.preguntar(e, releer, verComoQuedo)) return { error: erroresDeApi(e).general ?? "No se pudo completar la operación" };
      setDesactivando(false);
      if (cancelada) enfocar("[data-desactivar]");
      return { hecho: false };
    }
    setResultado({ esError: false, texto: `${nombre} fue desactivada.` });
    // Al dar de baja, la hoja sigue abierta con lo que queda por hacer.
    if (!dejaDeAtender) {
      setDesactivando(false);
      enfocar("[data-resultado]");
    }
    alCambiar({ is_active: false });
    return { hecho: true };
  }

  return (
    <FormularioDeSeccion seccion="Equipo" titulo={nombre} alVolver={alVolver}>
      <AvisoDeCambios hayCambios={hayCambios} />
      <div ref={contenido} className="ajustes-pila">
        <div className="ajustes-tarjeta">
          <h2 tabIndex={-1}>Datos</h2>
          {miembro.es_yo && <p>Sos vos.</p>}
          {miembro.invitacion_pendiente && <p>Invitación pendiente.</p>}
          <dl className="lista-datos">
            {miembro.email !== null && (
              <div>
                <dt>Email</dt>
                <dd>{miembro.email}</dd>
              </div>
            )}
            <div>
              <dt>Rol</dt>
              <dd>{miembro.is_owner ? "Owner" : "Staff"}</dd>
            </div>
            <div>
              <dt>Estado</dt>
              <dd>{miembro.is_active ? "Activo" : "Desactivado"}</dd>
            </div>
            <div>
              <dt>Desde</dt>
              <dd>{formatearFechaHora(miembro.created_at)}</dd>
            </div>
          </dl>
        </div>
        <form aria-label={`Permisos de ${nombre}`} onSubmit={(e) => void guardar(e)} noValidate>
          <fieldset className="ajustes-tarjeta" disabled={enCurso !== null}>
            <h2>Permisos</h2>
            {miembro.is_owner ? (
              <p>Todos (es owner)</p>
            ) : (
              <SelectorPermisos
                seleccion={seleccion}
                alCambiar={
                  edita
                    ? (nueva) => {
                        setResultado(null);
                        setSeleccion(nueva);
                      }
                    : undefined
                }
              />
            )}
            {!miembro.is_owner && retirados.length > 0 && <p>{retirados.map(etiquetaDePermiso).join(", ")}</p>}
          </fieldset>
          {edita && (
            <button type="submit" className="ajustes-guardar" data-permisos disabled={enCurso !== null}>
              {enCurso === "permisos" ? "Guardando…" : "Guardar"}
            </button>
          )}
        </form>
        {resultado && (
          <p
            data-resultado
            tabIndex={-1}
            role={resultado.esError ? "alert" : "status"}
            className={resultado.esError ? "lista-error" : undefined}
          >
            {resultado.texto}
          </p>
        )}
        {soyOwner && (miembro.is_owner || (miembro.is_active && !miembro.invitacion_pendiente)) && (
          <button
            type="button"
            className="ajustes-secundario"
            data-owner
            disabled={enCurso !== null}
            onClick={() =>
              void ejecutar(
                () => cambiarOwner(miembro.id, !miembro.is_owner),
                miembro.is_owner ? `${nombre} ya no es owner.` : `${nombre} ahora es owner.`,
                "[data-owner]",
                { is_owner: !miembro.is_owner },
              )
            }
          >
            {miembro.is_owner ? `Quitar owner a ${nombre}` : `Hacer owner a ${nombre}`}
          </button>
        )}
        {puedeTocar &&
          (miembro.is_active ? (
            <button
              type="button"
              className="ajustes-enlace"
              data-desactivar
              disabled={enCurso !== null}
              onClick={() => {
                setResultado(null);
                setDesactivando(true);
              }}
            >
              Desactivar a {nombre}
            </button>
          ) : (
            <button
              type="button"
              className="ajustes-secundario"
              data-reactivar
              disabled={enCurso !== null}
              onClick={() =>
                // No vuelve de una: la persona tiene que aceptar, como en una invitación nueva.
                void ejecutar(() => reactivarStaff(miembro.id), "Invitación enviada.", "[data-reactivar]", {
                  is_active: true,
                  invitacion_pendiente: true,
                })
              }
            >
              Reactivar a {nombre}
            </button>
          ))}
      </div>
      {duda.hoja}
      {desactivando && (
        <HojaDesactivar
          staffId={miembro.id}
          nombre={nombre}
          desactivar={desactivar}
          alCerrar={() => setDesactivando(false)}
          alTerminar={() => {
            setDesactivando(false);
            alVolver();
          }}
        />
      )}
    </FormularioDeSeccion>
  );
}
