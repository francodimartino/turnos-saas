import { useState } from "react";
import { useSesion } from "../../auth/SesionContext";
import { listarStaff, type MiembroStaff } from "../../api/staff";
import { CargaDeSeccion, SinPermiso } from "../../compartido/EstadosDeSeccion";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";
import { useListaYFormulario } from "../../compartido/useListaYFormulario";
import { usePermiso } from "../../compartido/usePermiso";
import { FichaDePersona } from "./FichaDePersona";
import { FormularioInvitacion } from "./FormularioInvitacion";
import "../../compartido/ajustes.css";
import "../../compartido/listas.css";

/** Cómo se nombra a una persona en botones y avisos: su nombre, o su email si todavía no tiene cuenta. */
const etiquetaDe = (m: MiembroStaff, i: number) => m.nombre ?? m.email ?? `Persona ${i + 1}`;

function Equipo() {
  const { estado } = useSesion();
  const soyOwner = estado.estado === "activa" && estado.sesion.isOwner;
  const { carga, recargar } = useCarga(listarStaff);
  const { contenedor, ...lista } = useListaYFormulario();
  const [aviso, setAviso] = useState<string | null>(null);

  // Las desactivadas van al final; el nombre de quien no tiene ninguno sale de su lugar en la lista del servidor.
  const personas =
    carga.estado === "lista"
      ? carga.datos.staff
          .map((m, i) => ({ m, nombre: etiquetaDe(m, i) }))
          .sort((a, b) => Number(b.m.is_active) - Number(a.m.is_active))
      : [];
  // Se guarda lo que se abrió: si la recarga posterior falla, la ficha y su mensaje siguen en pantalla.
  const [abierta, setAbierta] = useState<(typeof personas)[number] | null>(null);
  const [cargaVista, setCargaVista] = useState(carga);
  if (cargaVista !== carga) {
    setCargaVista(carga);
    const fresca = personas.find((p) => p.m.id === abierta?.m.id);
    if (fresca) setAbierta(fresca);
  }
  const elegida = abierta !== null && abierta.m.id === lista.abierto ? abierta : null;

  function abrir(id: string) {
    setAviso(null);
    setAbierta(personas.find((p) => p.m.id === id) ?? null);
    lista.abrir(id);
  }

  /** Lo que el servidor ya confirmó se ve en la ficha sin esperar la recarga. */
  function cambiada(id: string, cambio: Partial<MiembroStaff>) {
    setAbierta((actual) => (actual?.m.id === id ? { ...actual, m: { ...actual.m, ...cambio } } : actual));
    recargar();
  }

  return (
    <div ref={contenedor}>
      {soyOwner && lista.abierto === "nuevo" ? (
        <FormularioInvitacion
          alVolver={() => lista.volver()}
          alInvitar={(creado) => {
            setAviso(
              creado
                ? "Invitación enviada. La persona va a recibir un email para crear su cuenta."
                : "Esa persona ya estaba en el equipo: no se cambiaron sus permisos.",
            );
            recargar();
          }}
          alTerminar={() => lista.volver("[data-aviso]")}
          alDudar={recargar}
        />
      ) : elegida ? (
        <FichaDePersona
          key={elegida.m.id}
          miembro={elegida.m}
          nombre={elegida.nombre}
          soyOwner={soyOwner}
          alCambiar={(cambio) => cambiada(elegida.m.id, cambio)}
          alVolver={() => lista.volver()}
        />
      ) : (
        <section className="lista">
          <div className="lista-cabecera">
            <h1 tabIndex={-1}>Equipo</h1>
            {soyOwner && carga.estado === "lista" && (
              <Boton data-fila="nuevo" onClick={() => abrir("nuevo")}>
                Invitar a una persona
              </Boton>
            )}
          </div>
          {!soyOwner && (
            <p className="lista-nota">
              Podés activar y desactivar a las personas del equipo. Invitar, cambiar permisos y dar el rol de owner es
              solo del owner del local.
            </p>
          )}
          {aviso && (
            <p data-aviso tabIndex={-1} role="status">
              {aviso}
            </p>
          )}
          <CargaDeSeccion
            carga={carga}
            que="el equipo"
            reintentar={() => {
              recargar();
              lista.enfocar("h1");
            }}
          >
            {({ staff }) => (
              <>
                <ul className="lista-filas">
                  {personas.map(({ m, nombre }) => (
                    <li key={m.id}>
                      <button
                        type="button"
                        className={m.is_active ? "lista-fila" : "lista-fila lista-fila-apagada"}
                        data-fila={m.id}
                        onClick={() => abrir(m.id)}
                      >
                        <span className="lista-textos">
                          <strong>
                            {nombre}
                            {m.es_yo ? " (vos)" : ""}
                          </strong>
                          <small>
                            {m.is_owner ? "Owner" : "Staff"}
                            {!m.is_active ? " · desactivada" : m.invitacion_pendiente ? " · invitación pendiente" : ""}
                          </small>
                        </span>
                        <span aria-hidden="true">›</span>
                      </button>
                    </li>
                  ))}
                </ul>
                {staff.every((m) => m.es_yo) && <p className="lista-vacio">Por ahora estás solo vos.</p>}
              </>
            )}
          </CargaDeSeccion>
        </section>
      )}
    </div>
  );
}

export function PaginaStaff() {
  const puede = usePermiso("manage_staff");
  if (puede) return <Equipo />;
  return (
    <section className="lista">
      <div className="lista-cabecera">
        <h1>Equipo</h1>
      </div>
      <SinPermiso />
    </section>
  );
}
