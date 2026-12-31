import { useRef } from "react";
import { listarServicios } from "../../api/catalogo";
import { LIMITE_TURNOS, listarClientes, listarPacks, type Cliente } from "../../api/turnos";
import { CargaDeSeccion } from "../../compartido/EstadosDeSeccion";
import { packTerminado, vencimientoDePack } from "../../compartido/packs";
import { useCarga } from "../../compartido/useCarga";
import "../../compartido/listas.css";

async function cargar() {
  const [packs, clientes, servicios] = await Promise.all([listarPacks(), listarClientes(), listarServicios()]);
  return { packs, clientes, servicios };
}

function nombreDe(cliente: Cliente | undefined): string {
  if (!cliente) return "Cliente";
  if (cliente.sin_cliente_identificable) return "sin cliente identificable";
  return cliente.name ?? "Sin nombre";
}

/** Más → Packs: los packs de sesiones de todo el negocio. Se asignan y se consultan por persona en su ficha. */
export function PaginaPacks() {
  const { carga, recargar } = useCarga(cargar);
  const titulo = useRef<HTMLHeadingElement>(null);

  /** El "Reintentar" desaparece cuando la carga sale bien: el foco pasa antes al título, que no se va. */
  function reintentar() {
    titulo.current?.focus();
    recargar();
  }

  return (
    <section className="lista" aria-label="Packs">
      <div className="lista-cabecera">
        <h1 ref={titulo} tabIndex={-1}>
          Packs
        </h1>
      </div>
      <CargaDeSeccion carga={carga} que="los packs" reintentar={reintentar}>
        {({ packs, clientes, servicios }) =>
          packs.length === 0 ? (
            <p className="lista-vacio">Todavía no hay packs.</p>
          ) : (
            <>
              {packs.length >= LIMITE_TURNOS && <p className="lista-nota">Se muestran los primeros {LIMITE_TURNOS} packs.</p>}
              <ul className="lista-filas">
                {/* Los agotados y los vencidos van al final. */}
                {[...packs]
                  .sort((a, b) => Number(packTerminado(a)) - Number(packTerminado(b)))
                  .map((p) => (
                    <li key={p.id}>
                      <div className={packTerminado(p) ? "lista-fila lista-fila-apagada" : "lista-fila"}>
                        <span className="lista-textos">
                          <strong>{nombreDe(clientes.find((c) => c.id === p.end_customer_id))}</strong>
                          <span>
                            {servicios.find((s) => s.id === p.service_id)?.name ?? "Servicio"} · {p.used_sessions} de{" "}
                            {p.total_sessions}
                          </span>
                          <small>{vencimientoDePack(p)}</small>
                        </span>
                      </div>
                    </li>
                  ))}
              </ul>
            </>
          )
        }
      </CargaDeSeccion>
    </section>
  );
}
