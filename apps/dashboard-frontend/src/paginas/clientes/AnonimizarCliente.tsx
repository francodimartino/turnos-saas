import { useState } from "react";
import { anonimizarCliente, type Cliente, type ResultadoAnonimizar } from "../../api/clientes";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { useSesion } from "../../auth/SesionContext";
import { erroresDeApi } from "../../compartido/errores";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";

/** Palabra que hay que escribir para confirmar: anonimizar no se puede deshacer. */
export const PALABRA_CONFIRMACION = "ANONIMIZAR";

interface Props {
  cliente: Cliente;
  alAnonimizar: (resultado: ResultadoAnonimizar) => void;
}

function avisoCalendario(r: ResultadoAnonimizar): string | null {
  const { calendario } = r;
  if (calendario.estado === "error") {
    return "El cliente se anonimizó, pero no pudimos terminar de limpiar sus turnos de Google Calendar. Quedó registrado para revisarlo.";
  }
  if ((calendario.no_limpiados ?? 0) > 0) {
    return `El cliente se anonimizó, pero ${calendario.no_limpiados} de ${calendario.eventos} evento(s) de Google Calendar no se pudieron limpiar. Quedó registrado para revisarlo.`;
  }
  return null;
}

/** Mensaje tras anonimizar; vive fuera del botón porque la ficha se recarga y el botón desaparece. */
export function AvisoAnonimizado({ resultado }: { resultado: ResultadoAnonimizar }) {
  const aviso = avisoCalendario(resultado);
  return (
    <div>
      <p className="clientes-exito" role="status">El cliente fue anonimizado. Ya no se puede identificar a la persona.</p>
      {aviso && <p role="alert">{aviso}</p>}
    </div>
  );
}

/** Derecho al olvido: explica qué pasa, exige escribir una palabra y recién ahí llama al backend. */
export function AnonimizarCliente({ cliente, alAnonimizar }: Props) {
  const [abierto, setAbierto] = useState(false);
  const [texto, setTexto] = useState("");
  const [contrasena, setContrasena] = useState("");
  const { estado } = useSesion();
  // Quien no tiene segundo factor (staff en `aal1`) confirma con su contraseña actual; el resto, con un código TOTP.
  const pideContrasena = estado.estado === "activa" && !estado.sesion.isOwner && estado.sesion.aal !== "aal2";
  const [trabajando, setTrabajando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reautenticar = useReautenticar();

  async function confirmar() {
    setTrabajando(true);
    setError(null);
    try {
      const r = await reautenticar(() => anonimizarCliente(cliente.id, pideContrasena ? contrasena : undefined));
      setContrasena("");
      setTexto("");
      setAbierto(false);
      alAnonimizar(r);
    } catch (e) {
      // Cancelar el código no es un error: no se anonimizó nada y la confirmación sigue abierta.
      if (!esAccionCancelada(e)) setError(erroresDeApi(e).general ?? "No se pudo anonimizar");
    }
    setTrabajando(false);
  }

  /** Cancelar no deja nada escrito: en una PC compartida, quien reabra el panel no confirma con un clic. */
  function cancelar() {
    setTexto("");
    setContrasena("");
    setError(null);
    setAbierto(false);
  }

  if (!abierto) {
    return (
      <div className="clientes-destructiva">
        <Boton variante="secundario" onClick={() => setAbierto(true)}>
          Anonimizar a {cliente.name ?? "este cliente"}
        </Boton>
      </div>
    );
  }

  const coincide = texto.trim() === PALABRA_CONFIRMACION && (!pideContrasena || contrasena !== "");
  return (
    <div className="clientes-paso clientes-paso-peligro" role="group" aria-label="Confirmar anonimización">
      <h3>Anonimizar cliente (derecho al olvido)</h3>
      <p>
        <strong>Esta acción es irreversible.</strong> Se borran el nombre, el teléfono y los datos adicionales del
        cliente, y ya no se podrá saber quién es.
      </p>
      <ul>
        <li>Los turnos futuros que estén pendientes de aprobación se cancelan y liberan el horario.</li>
        <li>
          Los turnos ya confirmados y los pasados se conservan en el historial, pero se muestran sin cliente
          identificable.
        </li>
        <li>Los eventos de sus turnos se quitan de Google Calendar.</li>
      </ul>
      <form
        className="clientes-formulario"
        onSubmit={(e) => {
          e.preventDefault();
          if (coincide) void confirmar();
        }}
      >
        <Campo
          etiqueta={`Para confirmar, escribí ${PALABRA_CONFIRMACION}`}
          value={texto}
          autoComplete="off"
          onChange={(e) => setTexto(e.target.value)}
        />
        {pideContrasena && (
          <Campo
            etiqueta="Tu contraseña actual (para confirmar que sos vos)"
            type="password"
            autoComplete="current-password"
            maxLength={1024}
            value={contrasena}
            onChange={(e) => setContrasena(e.target.value)}
          />
        )}
        {error && <p role="alert">{error}</p>}
        <div className="clientes-botones">
          <Boton variante="peligro" type="submit" disabled={!coincide || trabajando}>
            Confirmar anonimización
          </Boton>
          <Boton variante="secundario" onClick={cancelar}>
            Cancelar
          </Boton>
        </div>
      </form>
    </div>
  );
}
