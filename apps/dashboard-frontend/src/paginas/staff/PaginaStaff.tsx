import { useState } from "react";
import type { Permiso } from "../../api/generado/permisos";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { useSesion } from "../../auth/SesionContext";
import {
  cambiarOwner,
  cambiarPermisos,
  desactivarStaff,
  listarStaff,
  reactivarStaff,
  type MiembroStaff,
} from "../../api/staff";
import { erroresDeApi } from "../../compartido/errores";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { TablaTarjetas } from "../../compartido/TablaTarjetas";
import { Boton } from "../../compartido/ui/Boton";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { formatearFechaHora } from "../../compartido/formato";
import { useCarga } from "../../compartido/useCarga";
import { esPermisoConocido, etiquetaDePermiso } from "./catalogoPermisos";
import { FormularioInvitacion } from "./FormularioInvitacion";
import { SelectorPermisos } from "./SelectorPermisos";

interface PropsEditor {
  nombre: string;
  miembro: MiembroStaff;
  alGuardar: () => void;
  alCancelar: () => void;
}

function EditorPermisos({ nombre, miembro, alGuardar, alCancelar }: PropsEditor) {
  const [seleccion, setSeleccion] = useState<Permiso[]>(miembro.permission_keys.filter(esPermisoConocido));
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const reautenticar = useReautenticar();

  async function guardar() {
    setEnviando(true);
    setError(null);
    try {
      await reautenticar(() => cambiarPermisos(miembro.id, seleccion));
      alGuardar();
    } catch (e) {
      // Cancelar el código no es un error: no se guardó nada y el editor sigue abierto.
      if (!esAccionCancelada(e)) setError(erroresDeApi(e).general ?? "No se pudieron guardar los permisos");
      setEnviando(false);
    }
  }

  return (
    <div className="ui-tarjeta gestion-tarjeta gestion-formulario" role="group" aria-label={`Permisos de ${nombre}`}>
      <SelectorPermisos legend={`Permisos de ${nombre}`} seleccion={seleccion} alCambiar={setSeleccion} />
      {error && <p role="alert">{error}</p>}
      <div className="gestion-botones">
        <Boton disabled={enviando} onClick={() => void guardar()}>
          Guardar permisos
        </Boton>
        <Boton variante="secundario" onClick={alCancelar}>
          Cancelar
        </Boton>
      </div>
    </div>
  );
}

/** Cómo se nombra a una persona en botones y avisos: su nombre, o su email si todavía no tiene cuenta. */
const etiquetaDe = (m: MiembroStaff, i: number) => m.nombre ?? m.email ?? `Persona ${i + 1}`;

export function PaginaStaff() {
  const { estado } = useSesion();
  const reautenticar = useReautenticar();
  const soyOwner = estado.estado === "activa" && estado.sesion.isOwner;
  const { carga, recargar } = useCarga(listarStaff);
  const [invitando, setInvitando] = useState(false);
  const [editando, setEditando] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function ejecutar(accion: () => Promise<unknown>, exito: string) {
    setError(null);
    setAviso(null);
    try {
      // Hacer owner, dar de baja a un owner y las demás escaladas piden un código TOTP reciente.
      await reautenticar(accion);
      setAviso(exito);
      recargar();
    } catch (e) {
      if (esAccionCancelada(e)) return;
      // Un 409 `ultimo_owner` trae su propio mensaje: explica qué hacer antes.
      setError(erroresDeApi(e).general ?? "No se pudo completar la operación");
    }
  }

  return (
    <section className="gestion">
      <h1>Equipo</h1>
      {!soyOwner && (
        <p className="gestion-nota">
          Podés activar y desactivar a las personas del equipo. Invitar, cambiar permisos y dar el rol de owner es
          solo del owner del local.
        </p>
      )}
      {aviso && (
        <p role="status" className="gestion-aviso">
          {aviso}
        </p>
      )}
      {error && (
        <p role="alert" className="gestion-aviso">
          {error}
        </p>
      )}
      <div className="gestion-bloques">
      <EstadoDeCarga carga={carga} reintentar={recargar}>
        {({ staff }) => (
          <>
            <TablaTarjetas
              columnas={["Persona", "Rol", "Estado", "Permisos", "Acciones"]}
              conAcciones
              filas={staff.map((m, i) => {
                const etiqueta = etiquetaDe(m, i);
                const puedeTocar = !m.is_owner || soyOwner;
                return {
                  clave: m.id,
                  celdas: [
                    <>
                      <strong>{etiqueta}</strong>
                      {m.es_yo ? " (vos)" : ""}
                      {m.invitacion_pendiente && <em> (invitación pendiente)</em>}
                      {m.nombre !== null && m.email !== null && <small>{m.email}</small>}
                      <small>Desde {formatearFechaHora(m.created_at)}</small>
                    </>,
                    <Pastilla tono={m.is_owner ? "marca" : "neutro"}>{m.is_owner ? "Owner" : "Staff"}</Pastilla>,
                    <Pastilla tono={m.is_active ? "exito" : "neutro"}>{m.is_active ? "Activo" : "Desactivado"}</Pastilla>,
                    m.is_owner
                      ? "Todos (es owner)"
                      : m.permission_keys.length === 0
                        ? "Ninguno"
                        : m.permission_keys.map(etiquetaDePermiso).join(", "),
                    <>
                      {soyOwner && !m.is_owner && (
                        <Boton variante="secundario" onClick={() => setEditando(m.id)}>
                          Editar permisos de {etiqueta}
                        </Boton>
                      )}
                      {soyOwner && (m.is_owner || (m.is_active && !m.invitacion_pendiente)) && (
                        <Boton
                          variante="secundario"
                          onClick={() =>
                            void ejecutar(
                              () => cambiarOwner(m.id, !m.is_owner),
                              m.is_owner ? `${etiqueta} ya no es owner.` : `${etiqueta} ahora es owner.`,
                            )
                          }
                        >
                          {m.is_owner ? `Quitar owner a ${etiqueta}` : `Hacer owner a ${etiqueta}`}
                        </Boton>
                      )}
                      {puedeTocar &&
                        (m.is_active ? (
                          <Boton
                            variante="secundario"
                            onClick={() => void ejecutar(() => desactivarStaff(m.id), `${etiqueta} fue desactivada.`)}
                          >
                            Desactivar a {etiqueta}
                          </Boton>
                        ) : (
                          <Boton
                            variante="secundario"
                            onClick={() => void ejecutar(() => reactivarStaff(m.id), `${etiqueta} fue reactivada.`)}
                          >
                            Reactivar a {etiqueta}
                          </Boton>
                        ))}
                    </>,
                  ],
                };
              })}
            />
            {soyOwner &&
              staff.map((m, i) =>
                editando === m.id ? (
                  <EditorPermisos
                    key={m.id}
                    nombre={etiquetaDe(m, i)}
                    miembro={m}
                    alGuardar={() => {
                      setEditando(null);
                      setAviso("Permisos actualizados.");
                      recargar();
                    }}
                    alCancelar={() => setEditando(null)}
                  />
                ) : null,
              )}
          </>
        )}
      </EstadoDeCarga>
      {soyOwner && !invitando && (
        <Boton className="gestion-principal" onClick={() => setInvitando(true)}>
          Invitar a una persona
        </Boton>
      )}
      {soyOwner && invitando && (
        <FormularioInvitacion
          alInvitar={(creado) => {
            setInvitando(false);
            setError(null);
            setAviso(
              creado
                ? "Invitación enviada. La persona va a recibir un email para crear su cuenta."
                : "Esa persona ya estaba en el equipo: no se cambiaron sus permisos.",
            );
            recargar();
          }}
          alCancelar={() => setInvitando(false)}
        />
      )}
      </div>
    </section>
  );
}
