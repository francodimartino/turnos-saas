import { useCallback, useState } from "react";
import { Estado } from "../../compartido/Estado";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { ProveedorEnVuelo } from "../../compartido/turnos/enVuelo";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { Agenda } from "./Agenda";
import { cargarBase } from "./base";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import { FormularioTurno } from "./FormularioTurno";
import { CambiosPendientes } from "./CambiosPendientes";
import { Packs } from "./Packs";
import { Pendientes } from "./Pendientes";

export function PaginaTurnos() {
  const puedeGestionar = usePermiso("approve_bookings");
  const { carga, recargar } = useCarga(cargarBase);
  // Cada cambio confirmado sube la versión: la agenda y los pendientes se vuelven a pedir al servidor.
  const [version, setVersion] = useState(0);
  const [aviso, setAviso] = useState<{ texto: string; esError: boolean } | null>(null);

  const alCambiar = useCallback<AlCambiar>((r, novedad) => {
    const texto = novedad?.error ?? ([novedad?.hecho, avisoDeResultado(r)].filter(Boolean).join(" ") || null);
    setAviso(texto === null ? null : { texto, esError: novedad?.error !== undefined });
    setVersion((v) => v + 1);
  }, []);

  return (
    <ProveedorEnVuelo>
      <section>
        <h1>Turnos</h1>
        {!puedeGestionar && <p>Solo podés ver los turnos: gestionarlos requiere un permiso que tu usuario no tiene.</p>}
        {aviso && <p role={aviso.esError ? "alert" : "status"}>{aviso.texto}</p>}
        <Estado carga={carga} reintentar={recargar}>
          {(base) => (
            <>
              {puedeGestionar && <FormularioTurno base={base} alCambiar={alCambiar} />}
              {puedeGestionar && <CambiosPendientes version={version} alCambiar={alCambiar} />}
              <Pendientes puedeGestionar={puedeGestionar} version={version} alCambiar={alCambiar} />
              <Agenda
                profesionales={base.profesionales}
                puedeGestionar={puedeGestionar}
                version={version}
                alCambiar={alCambiar}
              />
              <Packs base={base} puedeGestionar={puedeGestionar} />
            </>
          )}
        </Estado>
      </section>
    </ProveedorEnVuelo>
  );
}
