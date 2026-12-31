import { useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import { confirmarTelefono, detalleCliente, type Cliente, type ClienteFicha, type ResultadoUnion } from "../../api/clientes";
import { HojaDePregunta } from "../../compartido/AvisoDeCambios";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { fallaAlGuardar } from "../../compartido/errores";
import { formatearTelefono } from "./telefono";
import { UnirCliente } from "./UnirCliente";

type Paso =
  | { que: "cerrado" }
  | { que: "pregunta" }
  /** El número ya está en otra ficha. Sin nombre cuando quien mira no puede ver clientes. */
  | { que: "repetido"; otraId: string | null; otraNombre: string | null };

const texto = (v: unknown) => (typeof v === "string" && v !== "" ? v : null);

/** Toma el foco: el botón que se había tocado ya no está, o la ficha cambió debajo. */
function Resultado({ mensaje, rol }: { mensaje: string; rol: "status" | "alert" }) {
  const aviso = useRef<HTMLParagraphElement>(null);
  useEffect(() => aviso.current?.focus({ preventScroll: true }), []);
  return (
    <p ref={aviso} className="clientes-confirmacion" role={rol} tabIndex={-1}>
      {mensaje}
    </p>
  );
}

interface Props {
  cliente: Cliente;
  puedeUnir: boolean;
  /** La API respondió con la ficha ya confirmada. */
  alConfirmar: (nuevo: Cliente) => void;
  /** El número de la ficha ya no es el que se vio, o no se sabe cómo quedó: hay que volver a pedirla. */
  alRevisar: () => void;
  alUnir: (resultado: ResultadoUnion) => void;
}

/** Dar por bueno un teléfono que la persona escribió sola, con pregunta previa. Nunca une fichas por su cuenta. */
export function ConfirmarTelefono({ cliente, puedeUnir, alConfirmar, alRevisar, alUnir }: Props) {
  const [paso, setPaso] = useState<Paso>({ que: "cerrado" });
  const [trabajando, setTrabajando] = useState(false);
  const [fallo, setFallo] = useState(false);
  const [sinSaber, setSinSaber] = useState(false);
  const [resultado, setResultado] = useState<"confirmado" | "cambiado" | null>(null);
  const [union, setUnion] = useState<{ otra: ClienteFicha | null } | null>(null);
  const ocupado = useRef(false);
  const boton = useRef<HTMLButtonElement>(null);
  const volverAlBoton = useRef(false);
  const numero = cliente.phone ?? "";
  const quien = cliente.name ?? "esta persona";

  // Recién cuando la hoja que se abandonó ya no está y devolvió el foco a donde pudo.
  useEffect(() => {
    if (!volverAlBoton.current) return;
    volverAlBoton.current = false;
    boton.current?.focus();
  });

  function cerrar() {
    setPaso({ que: "cerrado" });
    setFallo(false);
  }

  async function confirmar() {
    if (ocupado.current) return;
    ocupado.current = true;
    setTrabajando(true);
    setFallo(false);
    try {
      const nuevo = await confirmarTelefono(cliente.id, numero);
      cerrar();
      setResultado("confirmado");
      alConfirmar(nuevo);
    } catch (e) {
      const codigo = e instanceof ErrorApi ? e.codigo : null;
      if (fallaAlGuardar(e)) {
        cerrar();
        setSinSaber(true);
      } else if (codigo === "cliente_duplicado" && e instanceof ErrorApi) {
        setPaso({ que: "repetido", otraId: texto(e.detalle.cliente_id), otraNombre: texto(e.detalle.cliente_nombre) });
      } else if (codigo === "telefono_cambiado") {
        cerrar();
        setResultado("cambiado");
        alRevisar();
      } else setFallo(true);
    }
    ocupado.current = false;
    setTrabajando(false);
  }

  /** Con la otra ficha a la vista se elige cuál queda; si no se puede leer, se la busca. */
  async function irAUnir(otraId: string | null, conNombre: boolean) {
    if (ocupado.current) return;
    ocupado.current = true;
    setTrabajando(true);
    const otra = otraId && conNombre ? await detalleCliente(otraId).catch(() => null) : null;
    ocupado.current = false;
    setTrabajando(false);
    cerrar();
    setUnion({ otra });
  }

  return (
    <>
      {resultado === "confirmado" && <Resultado rol="status" mensaje="Listo, quedó confirmado." />}
      {resultado === "cambiado" && (
        <Resultado rol="alert" mensaje="El teléfono de esta ficha cambió. Revisalo antes de confirmarlo." />
      )}
      {cliente.telefono_sin_comprobar && cliente.phone && (
        <div className="clientes-acciones">
          <button
            ref={boton}
            type="button"
            className="clientes-contorno"
            data-foco-de-respaldo
            onClick={() => {
              setResultado(null);
              setPaso({ que: "pregunta" });
            }}
          >
            Es su teléfono
          </button>
        </div>
      )}
      {paso.que === "pregunta" && (
        <HojaDePregunta
          key="pregunta"
          titulo={`¿Este teléfono es de ${quien}?`}
          confirmar={trabajando ? "Confirmando…" : fallo ? "Reintentar" : "Sí, es suyo"}
          volver="Volver"
          ocupado={trabajando}
          seguir={cerrar}
          salir={() => void confirmar()}
        >
          <p className="clientes-numero-grande">{formatearTelefono(numero)}</p>
          <p>
            El bot de Telegram va a reconocer a {quien} con este número y no va a crear otra ficha. Confirmalo solo si
            estás seguro.
          </p>
          {fallo && <p role="alert">No pudimos confirmarlo. El teléfono sigue sin comprobar.</p>}
        </HojaDePregunta>
      )}
      {paso.que === "repetido" && (
        <HojaDePregunta
          key="repetido"
          titulo="Ese teléfono ya está en otra ficha."
          confirmar={puedeUnir ? "Unir fichas" : "Volver"}
          volver="Volver"
          ocupado={trabajando}
          seguir={puedeUnir ? cerrar : undefined}
          salir={puedeUnir ? () => void irAUnir(paso.otraId, paso.otraNombre !== null) : cerrar}
        >
          <p className="clientes-repetido">
            {formatearTelefono(numero)} figura en {paso.otraNombre ? `la ficha de ${paso.otraNombre}` : "otra ficha"}.
          </p>
          {puedeUnir && <p>Si son la misma persona, uní las dos fichas.</p>}
        </HojaDePregunta>
      )}
      {union && (
        <UnirCliente
          cliente={cliente}
          desde={union}
          alCerrar={(unidas) => {
            setUnion(null);
            if (!unidas) volverAlBoton.current = true;
          }}
          alUnir={alUnir}
          alDudar={alRevisar}
        />
      )}
      {sinSaber && (
        <NoSabemosSiSeGuardo
          alVer={() => detalleCliente(cliente.id)}
          alVisto={() => {
            setSinSaber(false);
            volverAlBoton.current = true;
            alRevisar();
          }}
        />
      )}
    </>
  );
}
