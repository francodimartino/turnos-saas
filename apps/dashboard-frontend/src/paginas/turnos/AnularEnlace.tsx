import { useEffect, useRef, useState } from "react";
import { detalleTurno } from "../../api/agenda";
import { anularEnlace } from "../../api/turnos";
import { HojaDePregunta } from "../../compartido/AvisoDeCambios";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { fallaAlGuardar } from "../clientes/estadosClientes";

/** `no`: no hay un enlace que anular; `anulado`: se acaba de anular acá. */
export type EstadoDeEnlace = "no" | "en_uso" | "anulado";

/** Toma el foco: lo que se había tocado ya no está. */
function Anulado() {
  const aviso = useRef<HTMLParagraphElement>(null);
  useEffect(() => aviso.current?.focus({ preventScroll: true }), []);
  return (
    <p ref={aviso} className="turno-enlace-anulado" role="status" tabIndex={-1}>
      Listo, anulaste el enlace. El próximo mensaje lleva uno nuevo.
    </p>
  );
}

interface Props {
  turnoId: string;
  nombre: string;
  estado: EstadoDeEnlace;
  alCambiar: (estado: EstadoDeEnlace) => void;
}

/** Cortar el enlace privado que tiene el cliente, con pregunta previa. No toca el turno ni le avisa. */
export function AnularEnlace({ turnoId, nombre, estado, alCambiar }: Props) {
  const [preguntando, setPreguntando] = useState(false);
  const [trabajando, setTrabajando] = useState(false);
  const [fallo, setFallo] = useState(false);
  const [sinSaber, setSinSaber] = useState(false);
  const ocupado = useRef(false);
  const visto = useRef<boolean | null>(null);

  function cerrar() {
    setPreguntando(false);
    setFallo(false);
  }

  async function anular() {
    if (ocupado.current) return;
    ocupado.current = true;
    setTrabajando(true);
    setFallo(false);
    try {
      await anularEnlace(turnoId);
      cerrar();
      alCambiar("anulado");
    } catch (e) {
      if (fallaAlGuardar(e)) {
        cerrar();
        setSinSaber(true);
      } else setFallo(true);
    }
    ocupado.current = false;
    setTrabajando(false);
  }

  return (
    <>
      {estado === "anulado" && <Anulado />}
      {estado === "en_uso" && (
        <button type="button" className="turno-enlace-anular" onClick={() => setPreguntando(true)}>
          Anular el enlace del cliente
        </button>
      )}
      {preguntando && (
        <HojaDePregunta
          titulo={`¿Anular el enlace de ${nombre}?`}
          confirmar={trabajando ? "Anulando…" : fallo ? "Reintentar" : "Sí, anular"}
          volver="Volver"
          ocupado={trabajando}
          seguir={cerrar}
          salir={() => void anular()}
        >
          <p>El enlace que tiene deja de funcionar. El próximo mensaje lleva uno nuevo. No le avisamos.</p>
          {fallo && <p role="alert">No pudimos anularlo. El enlace sigue funcionando.</p>}
        </HojaDePregunta>
      )}
      {sinSaber && (
        <NoSabemosSiSeGuardo
          alVer={async () => {
            visto.current = null;
            visto.current = (await detalleTurno(turnoId)).enlace_en_uso;
          }}
          alVisto={() => {
            setSinSaber(false);
            alCambiar(visto.current ? "en_uso" : "no");
          }}
        />
      )}
    </>
  );
}
