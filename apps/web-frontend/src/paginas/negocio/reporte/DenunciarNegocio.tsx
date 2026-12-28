import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { denunciarNegocio, type MotivoDeDenuncia } from "../../../api/reportes";
import { useTurnstile, type ResultadoDeEnvio } from "../../../compartido/acceso/WidgetTurnstile";
import { mensajeAlDenunciar } from "./mensajes";
import { largoEnCaracteres, MAX_LARGO_TEXTO, MOTIVOS, validar, type ErroresDelFormulario } from "./validacion";
import "../../../compartido/acceso/formularios.css";
import "./reporte.css";

/**
 * "Reportar este negocio": un enlace al pie de la página que abre un formulario (motivo y detalle) con la verificación
 * anti-bots. No pide ni guarda datos de quien denuncia, y nada queda en el almacenamiento del navegador.
 */
export function DenunciarNegocio({ slug }: { slug: string }) {
  const [abierto, setAbierto] = useState(false);
  const [enviado, setEnviado] = useState(false);
  const idPanel = useId();
  const boton = useRef<HTMLButtonElement | null>(null);

  const cerrar = () => {
    setAbierto(false);
    setEnviado(false);
    boton.current?.focus();
  };

  return (
    <section className="denunciar" aria-label="Reportar este negocio">
      <button
        ref={boton}
        type="button"
        className="denunciar-enlace"
        aria-expanded={abierto}
        aria-controls={idPanel}
        onClick={() => (abierto ? cerrar() : setAbierto(true))}
      >
        Reportar este negocio
      </button>
      <div id={idPanel}>
        {abierto && (enviado ? <ReporteRecibido onCerrar={cerrar} /> : <FormularioDeReporte slug={slug} onEnviado={() => setEnviado(true)} onCancelar={cerrar} />)}
      </div>
    </section>
  );
}

function ReporteRecibido({ onCerrar }: { onCerrar: () => void }) {
  const titulo = useRef<HTMLParagraphElement | null>(null);
  useEffect(() => titulo.current?.focus(), []);
  return (
    <div className="denunciar-panel">
      <p ref={titulo} role="status" tabIndex={-1} className="aviso-resultado">
        <strong>Recibimos tu reporte.</strong> Lo vamos a revisar. Gracias por avisarnos.
      </p>
      <button type="button" className="boton boton-secundario" onClick={onCerrar}>
        Cerrar
      </button>
    </div>
  );
}

function FormularioDeReporte({ slug, onEnviado, onCancelar }: { slug: string; onEnviado: () => void; onCancelar: () => void }) {
  const [motivo, setMotivo] = useState<MotivoDeDenuncia | null>(null);
  const [texto, setTexto] = useState("");
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);
  const turnstile = useTurnstile("denunciar");
  const id = useId();
  const idTexto = `${id}-texto`;
  const idErrorTexto = `${id}-error-texto`;
  const idErrorMotivo = `${id}-error-motivo`;
  const idContador = `${id}-contador`;

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  const intentar = async (): Promise<ResultadoDeEnvio> => {
    const { errores: faltas, texto: limpio } = validar(motivo, texto);
    if (faltas !== null || motivo === null) {
      setErrores(faltas ?? {});
      setMensaje(null);
      document.getElementById(faltas?.motivo ? `${id}-motivo-0` : idTexto)?.focus();
      return "sin_enviar";
    }
    setErrores({});
    setMensaje(null);
    try {
      await denunciarNegocio(slug, { motivo, texto: limpio, turnstile_token: turnstile.token }, control.current?.signal);
      return "enviado";
    } catch (e) {
      if (control.current?.signal.aborted) return "rechazado";
      setMensaje(mensajeAlDenunciar(e));
      return "rechazado";
    }
  };

  const alEnviar = async (e: FormEvent) => {
    e.preventDefault();
    if (enCurso.current) return;
    if (turnstile.activo && turnstile.token === null) return;
    enCurso.current = true;
    setEnviando(true);
    try {
      const resultado = await intentar();
      turnstile.tras(resultado);
      if (resultado === "enviado" && !control.current?.signal.aborted) onEnviado();
    } finally {
      enCurso.current = false;
      if (!control.current?.signal.aborted) setEnviando(false);
    }
  };

  const largo = largoEnCaracteres(texto.trim());
  const describeTexto = [idContador, errores.texto ? idErrorTexto : null].filter(Boolean).join(" ");

  return (
    <form className="formulario denunciar-panel" noValidate aria-label="Reportar este negocio" onSubmit={(e) => void alEnviar(e)}>
      <p>Contanos qué pasa con este negocio. No te pedimos tus datos.</p>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <fieldset className="campo denunciar-motivos" aria-describedby={errores.motivo ? idErrorMotivo : undefined}>
        <legend>Motivo</legend>
        {MOTIVOS.map((m, i) => (
          <label key={m.valor} className="casilla">
            <input
              id={`${id}-motivo-${i}`}
              type="radio"
              name={`${id}-motivo`}
              value={m.valor}
              checked={motivo === m.valor}
              aria-invalid={errores.motivo ? true : undefined}
              onChange={() => setMotivo(m.valor)}
            />
            {m.etiqueta}
          </label>
        ))}
        {errores.motivo && (
          <p id={idErrorMotivo} role="alert" className="campo-error">
            {errores.motivo}
          </p>
        )}
      </fieldset>
      <div className="campo">
        <label htmlFor={idTexto}>{motivo === "otro" ? "Detalle (obligatorio)" : "Detalle (opcional)"}</label>
        <textarea
          id={idTexto}
          rows={5}
          value={texto}
          aria-invalid={errores.texto ? true : undefined}
          aria-describedby={describeTexto}
          autoComplete="off"
          onChange={(e) => setTexto(e.target.value)}
        />
        <p id={idContador} className="campo-ayuda">
          {largo} de {MAX_LARGO_TEXTO} caracteres
        </p>
        {errores.texto && (
          <p id={idErrorTexto} role="alert" className="campo-error">
            {errores.texto}
          </p>
        )}
      </div>
      {turnstile.widget}
      <div className="acciones">
        <button type="submit" className="boton" disabled={enviando || (turnstile.activo && turnstile.token === null)}>
          {enviando ? "Enviando el reporte…" : "Enviar el reporte"}
        </button>
        <button type="button" className="boton boton-secundario" onClick={onCancelar}>
          Cancelar
        </button>
      </div>
    </form>
  );
}
