import { useState } from "react";
import type { Turno } from "../../api/turnos";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { ProveedorEnVuelo, useEnVuelo } from "../../compartido/turnos/enVuelo";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import { EsperanTuOk } from "../../compartido/turnos/EsperanTuOk";
import { useAhora } from "../../compartido/turnos/useAhora";
import { usePedidos } from "../../compartido/turnos/usePedidos";

interface Props {
  alCerrar: () => void;
  /** Algo pudo haber cambiado: hay que volver a pedir Hoy. */
  alCambiar: () => void;
}

const clave = (t: Turno) => `${t.id}|${t.starts_at_propuesto}`;

function Contenido({ alCerrar, alCambiar }: Props) {
  const [version, setVersion] = useState(0);
  const [aviso, setAviso] = useState<{ texto: string; esError: boolean } | null>(null);
  // Lo que el servidor ya dio por resuelto sale de la lista sin esperar la recarga: no se puede tocar de nuevo.
  const [resueltos, setResueltos] = useState<ReadonlySet<string>>(new Set());
  const pedidos = usePedidos(version, true);
  const ahora = useAhora();
  const { ocupados } = useEnVuelo();

  const cambiar: AlCambiar = (resultado, novedad) => {
    const texto = novedad?.error ?? ([novedad?.hecho, avisoDeResultado(resultado)].filter(Boolean).join(" ") || null);
    setAviso(texto === null ? null : { texto, esError: novedad?.error !== undefined });
    if (novedad?.hecho !== undefined) {
      const hechos = [...pedidos.nuevos, ...pedidos.cambios].filter((t) => t.id === novedad.turnoId).map(clave);
      setResueltos((antes) => new Set([...antes, ...hechos]));
    }
    setVersion((v) => v + 1);
    alCambiar();
  };

  const falta = (t: Turno) => !resueltos.has(clave(t));
  return (
    <EsperanTuOk
      pedidos={{ ...pedidos, nuevos: pedidos.nuevos.filter(falta), cambios: pedidos.cambios.filter(falta) }}
      ahora={ahora}
      alCambiar={cambiar}
      alCerrar={alCerrar}
      bloqueada={ocupados.size > 0}
      aviso={
        aviso && (
          <p className="hoy-aviso" role={aviso.esError ? "alert" : "status"}>
            {aviso.texto}
          </p>
        )
      }
    />
  );
}

/** La hoja "Esperan tu OK" abierta desde Hoy. Las listas se piden recién al abrirla. */
export function HojaRevisar(props: Props) {
  return (
    <ProveedorEnVuelo>
      <Contenido {...props} />
    </ProveedorEnVuelo>
  );
}
