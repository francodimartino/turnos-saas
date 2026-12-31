import { useCallback, useState } from "react";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import "./agenda.css";
import { Agenda } from "./Agenda";
import { cargarBase } from "./base";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { ProveedorEnVuelo } from "../../compartido/turnos/enVuelo";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import { EsperanTuOk } from "../../compartido/turnos/EsperanTuOk";
import { ErrorDeAgenda, EsqueletoAgenda } from "./estadosAgenda";
import { FormularioTurno } from "./FormularioTurno";
import { Packs } from "./Packs";
import { usePedidos } from "../../compartido/turnos/usePedidos";
import { useAhora } from "../../compartido/turnos/useAhora";

/** La sección Agenda: el día y la semana, los pedidos que esperan el OK, el alta de turnos y los packs. */
export function PaginaTurnos() {
  // Cambiar un turno pide además poder verlo.
  const puedeVer = usePermiso("view_bookings");
  const puedeGestionar = usePermiso("approve_bookings") && puedeVer;
  const { carga, recargar } = useCarga(cargarBase);
  // Cada cambio confirmado sube la versión: la agenda y los pedidos se vuelven a pedir al servidor.
  const [version, setVersion] = useState(0);
  const [aviso, setAviso] = useState<{ texto: string; esError: boolean; turnoId: string | null } | null>(null);
  const [hoja, setHoja] = useState<"alta" | "pedidos" | null>(null);
  const pedidos = usePedidos(version, puedeGestionar);
  const ahora = useAhora();

  const alCambiar = useCallback<AlCambiar>((r, novedad) => {
    const texto = novedad?.error ?? ([novedad?.hecho, avisoDeResultado(r)].filter(Boolean).join(" ") || null);
    setAviso(texto === null ? null : { texto, esError: novedad?.error !== undefined, turnoId: novedad?.turnoId ?? null });
    setVersion((v) => v + 1);
  }, []);
  /** El aviso se olvida al pasar a otra cosa; con `soloDe`, solo si habla de ese turno. */
  const olvidarAviso = useCallback((soloDe?: string) => {
    setAviso((a) => (soloDe === undefined || a?.turnoId === soloDe ? null : a));
  }, []);
  const abrirAlta = () => {
    setAviso(null);
    setHoja("alta");
  };
  // Lo que se avisa de un turno no se muestra en el alta: queda para la agenda.
  const cerrarAlta = () => {
    setHoja(null);
    setAviso((a) => (a?.turnoId ? a : null));
  };
  const cerrarHoja = () => {
    setHoja(null);
    setAviso(null);
  };

  const nodoAviso = aviso && (
    <p className="agenda-aviso" role={aviso.esError ? "alert" : "status"}>
      {aviso.texto}
    </p>
  );

  return (
    <ProveedorEnVuelo>
      <section className="agenda-pagina">
        {puedeVer && !puedeGestionar && <p>Solo podés ver los turnos: gestionarlos requiere un permiso que tu usuario no tiene.</p>}
        {carga.estado === "cargando" && <EsqueletoAgenda />}
        {carga.estado === "error" && <ErrorDeAgenda alReintentar={recargar} />}
        {carga.estado === "lista" && (
          <>
            <Agenda
              profesionales={carga.datos.profesionales}
              puedeGestionar={puedeGestionar}
              version={version}
              alCambiar={alCambiar}
              pedidos={pedidos}
              aviso={hoja === null ? nodoAviso : null}
              avisoDe={aviso?.turnoId ?? null}
              alOlvidarAviso={olvidarAviso}
              alRevisar={() => {
                setAviso(null);
                setHoja("pedidos");
              }}
              alAbrirAlta={abrirAlta}
              nuevoTurno={
                puedeGestionar && (
                  <FormularioTurno
                    base={carga.datos}
                    alCambiar={alCambiar}
                    abierto={hoja === "alta"}
                    alAbrir={abrirAlta}
                    alCerrar={cerrarAlta}
                    aviso={aviso?.turnoId ? null : nodoAviso}
                  />
                )
              }
            />
            {puedeGestionar && hoja === "pedidos" && (
              <EsperanTuOk pedidos={pedidos} ahora={ahora} alCambiar={alCambiar} alCerrar={cerrarHoja} aviso={nodoAviso} />
            )}
            <Packs base={carga.datos} puedeGestionar={puedeGestionar} />
          </>
        )}
      </section>
    </ProveedorEnVuelo>
  );
}
