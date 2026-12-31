import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  detalleCliente,
  type Cliente,
  type ClienteFicha,
  type ResultadoAnonimizar,
  type ResultadoUnion,
} from "../../api/clientes";
import type { CampoExtra } from "../../compartido/camposExtra";
import { formatearFechaHora } from "../../compartido/formato";
import { NotasInternas } from "../../compartido/NotasInternas";
import { Talon } from "../../compartido/ui/Talon";
import { useCarga } from "../../compartido/useCarga";
import { AnonimizarCliente } from "./AnonimizarCliente";
import { ConfirmarTelefono } from "./ConfirmarTelefono";
import { errorDeCarga, Esqueleto, FalloDeCarga } from "./estadosClientes";
import { cadaCuanto, fechaCorta, turnoCorto } from "./fechas";
import { FormularioCliente } from "./FormularioCliente";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import { PacksCliente } from "./PacksCliente";
import { formatearTelefono } from "./telefono";
import { UnirCliente } from "./UnirCliente";

export function nombreVisible(c: { sin_cliente_identificable: boolean; name: string | null }): string {
  return c.sin_cliente_identificable ? "Cliente anonimizado" : (c.name ?? "Sin nombre");
}

function etiquetaCanal(canal: string): string {
  if (canal === "telegram") return "Telegram";
  if (canal === "email") return "Email";
  if (canal === "whatsapp") return "WhatsApp";
  return "Otro canal";
}

/** Confirmación de la unión: toma el foco, porque lo que se tocó estaba en la hoja que se cerró. */
function AvisoUnion() {
  const aviso = useRef<HTMLParagraphElement>(null);
  useEffect(() => aviso.current?.focus(), []);
  return (
    <p ref={aviso} className="clientes-confirmacion" role="status" tabIndex={-1}>
      Las fichas se unieron. La otra ficha quedó anonimizada.
    </p>
  );
}

/** El nombre toma el foco al abrirse la ficha: en el celular la lista (y lo que se tocó) deja de verse. */
function TituloFicha({ texto }: { texto: string }) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);
  useTituloAjustado(titulo);
  return (
    <h2 ref={titulo} tabIndex={-1} data-foco-de-respaldo>
      {texto}
    </h2>
  );
}

function Cifras({ cliente }: { cliente: ClienteFicha }) {
  const { visitas, intervalo_dias: intervalo, ultima_visita: ultima } = cliente;
  return (
    <ul className="clientes-cifras" aria-label="Visitas">
      <li>
        <span className="clientes-cifra">{visitas}</span>
        <span>{visitas === 1 ? "visita" : "visitas"}</span>
      </li>
      <li>
        <span className="clientes-cifra">{intervalo ? cadaCuanto(intervalo) : "—"}</span>
        <span>viene cada</span>
        {!intervalo && <span>Todavía no hay un ritmo</span>}
      </li>
      <li>
        <span className="clientes-cifra">{ultima ? fechaCorta(ultima) : "—"}</span>
        <span>última vez</span>
      </li>
    </ul>
  );
}

interface Props {
  id: string;
  camposExtra: readonly CampoExtra[];
  puedeEditar: boolean;
  puedeAnonimizar: boolean;
  puedeUnir: boolean;
  /** Aviso de una unión que dejó esta ficha. */
  unida: boolean;
  alCambiar: () => void;
  alAbrirHoja: () => void;
  alUnir: (resultado: ResultadoUnion) => void;
  alAnonimizar: (resultado: ResultadoAnonimizar) => void;
  alCerrar: () => void;
  alFallarNotas: (mensaje: string) => void;
}

export function FichaCliente({
  id,
  camposExtra,
  puedeEditar,
  puedeAnonimizar,
  puedeUnir,
  unida,
  alCambiar,
  alAbrirHoja,
  alUnir,
  alAnonimizar,
  alCerrar,
  alFallarNotas,
}: Props) {
  const cargar = useCallback(
    () =>
      detalleCliente(id).catch((e: unknown) => {
        throw errorDeCarga(e, "la ficha");
      }),
    [id],
  );
  const { carga, recargar } = useCarga(cargar);
  const [editando, setEditando] = useState(false);
  // Una unión mueve los packs a esta ficha: se vuelven a pedir.
  const [versionPacks, setVersionPacks] = useState(0);

  // La respuesta del guardado trae los datos ya normalizados: se usan hasta que llega la ficha nueva.
  const [guardado, setGuardado] = useState<{ sobre: ClienteFicha; datos: Cliente } | null>(null);
  const volver = useRef<HTMLButtonElement>(null);
  const caja = useRef<HTMLDivElement>(null);
  // Tras guardar el foco queda en el nombre; si lo que lo tenía desaparece (falla al volver a pedir), en "‹ Clientes".
  const [ediciones, setEdiciones] = useState(0);
  useEffect(() => {
    if (ediciones > 0) caja.current?.querySelector("h2")?.focus();
  }, [ediciones]);
  useLayoutEffect(() => {
    if (document.activeElement === document.body) volver.current?.focus();
  }, [carga]);

  // Una unión o anonimización sin confirmar pudo haberse aplicado: se vuelve a pedir todo para que se pueda revisar.
  function revisar() {
    recargar();
    setVersionPacks((v) => v + 1);
    alCambiar();
  }

  function unirDesdeLaFicha(r: ResultadoUnion) {
    if (r.cliente.id === id) {
      recargar();
      setVersionPacks((v) => v + 1);
    }
    alUnir(r);
  }

  function datos(original: ClienteFicha) {
    const c = guardado?.sobre === original ? { ...original, ...guardado.datos } : original;
    if (c.sin_cliente_identificable) {
      return (
        <>
          <TituloFicha texto={nombreVisible(c)} />
          <p>
            Este cliente fue anonimizado
            {c.deleted_at ? ` el ${formatearFechaHora(c.deleted_at)}` : ""}: no quedan datos que lo identifiquen.
          </p>
        </>
      );
    }
    return (
      <>
        <TituloFicha texto={nombreVisible(c)} />
        <p className="clientes-contacto">
          <span>{c.phone ? formatearTelefono(c.phone) : "Sin teléfono"}</span>
          {c.phone && c.telefono_sin_comprobar && (
            <>
              {" "}
              <span className="clientes-sin-comprobar">Sin comprobar</span>
            </>
          )}
          <span aria-hidden="true"> · </span>
          <span>{c.email ?? "Sin email"}</span>
        </p>
        {puedeEditar && (
          <ConfirmarTelefono
            key={c.id}
            cliente={c}
            puedeUnir={puedeUnir}
            alConfirmar={(nuevo) => {
              setGuardado({ sobre: original, datos: nuevo });
              recargar();
              alCambiar();
            }}
            alRevisar={revisar}
            alUnir={unirDesdeLaFicha}
          />
        )}
        {c.canales.length > 0 && (
          <ul className="clientes-canales" aria-label="Canales del cliente">
            {c.canales.map((k, i) => (
              <li key={`${k.canal}-${i}`}>
                {etiquetaCanal(k.canal)} ({k.verificado ? "verificado" : "sin verificar"})
              </li>
            ))}
          </ul>
        )}
        {camposExtra.length > 0 && (
          <dl className="clientes-extras">
            {camposExtra.map((x) => (
              <div key={x.key}>
                <dt>{x.label}</dt>
                <dd>{String(c.extra_data?.[x.key] ?? "-")}</dd>
              </div>
            ))}
          </dl>
        )}
        {puedeEditar && (
          <div className="clientes-acciones">
            <button
              type="button"
              className="clientes-contorno"
              onClick={() => {
                alAbrirHoja();
                setEditando(true);
              }}
            >
              Editar
            </button>
          </div>
        )}
        <Cifras cliente={c} />
        <PacksCliente key={versionPacks} clienteId={c.id} nombre={nombreVisible(c)} />
        {c.proximo_turno && (
          <section aria-label="Próximo turno">
            <h3>Próximo turno</h3>
            <Talon variante="tarea" className="clientes-proximo">
              <strong>{turnoCorto(c.proximo_turno)}</strong>
            </Talon>
          </section>
        )}
        <NotasInternas
          key={c.id}
          clienteId={c.id}
          nombre={nombreVisible(c)}
          notas={c.notas}
          puedeEditar={puedeEditar}
          alFallarAfuera={alFallarNotas}
        />
        {(puedeUnir || puedeAnonimizar) && (
          <div className="clientes-pie">
            {puedeUnir && (
              <UnirCliente cliente={c} alUnir={unirDesdeLaFicha} alDudar={revisar} />
            )}
            {puedeAnonimizar && <AnonimizarCliente cliente={c} alAnonimizar={alAnonimizar} alDudar={revisar} />}
          </div>
        )}
        {editando && (
          <FormularioCliente
            inicial={c}
            camposExtra={camposExtra}
            alDudar={() => {
              setEditando(false);
              revisar();
            }}
            alGuardar={(nuevo) => {
              if (nuevo) setGuardado({ sobre: original, datos: nuevo });
              setEditando(false);
              setEdiciones((n) => n + 1);
              recargar();
              alCambiar();
            }}
            alCancelar={() => setEditando(false)}
            alVerExistente={() => setEditando(false)}
          />
        )}
      </>
    );
  }

  return (
    <div ref={caja} className="clientes-ficha" role="region" aria-label="Detalle del cliente">
      <button ref={volver} type="button" className="clientes-volver" data-foco-de-respaldo onClick={alCerrar}>
        ‹ Clientes
      </button>
      {unida && <AvisoUnion />}
      {carga.estado === "cargando" && <Esqueleto que="la ficha" />}
      {carga.estado === "error" && <FalloDeCarga mensaje={carga.mensaje} reintentar={recargar} />}
      {carga.estado === "lista" && datos(carga.datos)}
    </div>
  );
}
