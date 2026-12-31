import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { borrarMisDatos, verMisDatos, type MisDatos } from "../../api/datos";
import { ErrorApi } from "../../api/cliente";
import type { Negocio } from "../../api/negocios";
import { reautenticar } from "../../api/sesion";
import { AccesoConCodigo } from "../../compartido/acceso/AccesoConCodigo";
import { zonaValida } from "../../compartido/horarios/fechas";
import { Boton } from "../../compartido/ui/Boton";
import { AVISO_DE_BORRADO } from "../avisoDeBorrado";
import { BorrarDatos } from "./BorrarDatos";
import { DatosPropios } from "./DatosPropios";
import { EditarDatos, type Borrador } from "./EditarDatos";
import { borradoIncierto, CODIGO_VENCIDO, esSesionInvalida, mensajeAlBorrar, mensajeAlVer, pideCodigoReciente, SESION_VENCIDA } from "./mensajes";
import "./misDatos.css";

type Vista =
  | { tipo: "cargando" }
  | { tipo: "error"; mensaje: string }
  /** No hay sesión: ingreso completo por código. */
  | { tipo: "ingreso"; aviso: string | null }
  /** Hay sesión pero el último código es viejo: se verifica de nuevo. */
  | { tipo: "verificar"; aviso: string | null }
  | { tipo: "listo"; datos: MisDatos };

const INTRO_INGRESO = "Para ver, cambiar o borrar tus datos, ingresá con el email con el que reservaste. Te mandamos un código.";
const INTRO_VERIFICAR =
  "Por seguridad, para ver, cambiar o borrar tus datos necesitamos que confirmes de nuevo tu email. Escribí el email con el que reservaste y te mandamos un código.";

/**
 * "Mis datos" de un negocio: lo que el negocio guarda de la persona, su edición y el borrado. Pide la sesión y un código reciente: sin
 * sesión hace el ingreso por código; con la sesión pero sin código reciente, lo verifica de nuevo. Nada se guarda en el
 * navegador: los datos viven solo en el estado de la pantalla.
 */
export function PanelDeMisDatos({ negocio }: { negocio: Negocio }) {
  const slug = negocio.slug;
  const zona = zonaValida(negocio.zona_horaria);
  const navegar = useNavigate();
  const [vista, setVista] = useState<Vista>({ tipo: "cargando" });
  const [borrador, setBorrador] = useState<Borrador | null>(null);
  const [intento, setIntento] = useState(0);
  const [confirmando, setConfirmando] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [errorDeBorrado, setErrorDeBorrado] = useState<string | null>(null);
  const [borradoDudoso, setBorradoDudoso] = useState(false);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  useEffect(() => {
    const c = new AbortController();
    verMisDatos(slug, c.signal).then(
      (datos) => {
        if (!c.signal.aborted) setVista({ tipo: "listo", datos });
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        if (esSesionInvalida(e)) setVista({ tipo: "ingreso", aviso: null });
        else if (pideCodigoReciente(e)) setVista({ tipo: "verificar", aviso: null });
        else setVista({ tipo: "error", mensaje: mensajeAlVer(e) });
      },
    );
    return () => c.abort();
  }, [slug, intento]);

  const recargar = useCallback(() => {
    setVista({ tipo: "cargando" });
    setIntento((n) => n + 1);
  }, []);

  const alVerificar = useCallback(() => {
    setConfirmando(false);
    setErrorDeBorrado(null);
    setBorradoDudoso(false);
    recargar();
  }, [recargar]);

  /** Volver a verificar el código en la sesión que ya hay; si la sesión ya no existe, queda el ingreso completo. */
  const canjearReautenticando = useCallback(async (s: string, email: string, codigo: string, senal: AbortSignal) => {
    try {
      await reautenticar(s, email, codigo, senal);
    } catch (e) {
      // Un código malo también es 401, pero con otro código: solo `sesion_invalida` es "ya no hay sesión".
      if (e instanceof ErrorApi && e.codigo === "sesion_invalida" && !senal.aborted) setVista({ tipo: "ingreso", aviso: SESION_VENCIDA });
      throw e;
    }
  }, []);

  const borrar = async () => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setBorrando(true);
    setErrorDeBorrado(null);
    setBorradoDudoso(false);
    try {
      await borrarMisDatos(slug, senal);
      if (senal.aborted) return;
      // La sesión terminó con el borrado: se vuelve a la página del negocio, que lo avisa.
      navegar(`/${slug}`, { state: AVISO_DE_BORRADO });
    } catch (e) {
      if (senal.aborted) return;
      setConfirmando(false);
      if (esSesionInvalida(e)) setVista({ tipo: "ingreso", aviso: SESION_VENCIDA });
      else if (pideCodigoReciente(e)) setVista({ tipo: "verificar", aviso: CODIGO_VENCIDO });
      else {
        setConfirmando(true);
        setBorradoDudoso(borradoIncierto(e));
        setErrorDeBorrado(mensajeAlBorrar(e));
      }
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setBorrando(false);
    }
  };

  return (
    <section className="mis-datos" aria-labelledby="mis-datos-titulo">
      <Link to={`/${slug}/mis-turnos`} className="ui-enlace-suelto mis-datos-volver">
        <span aria-hidden="true">‹ </span>Mis turnos
      </Link>
      <h2 id="mis-datos-titulo" tabIndex={-1}>
        Mis datos
      </h2>

      {vista.tipo === "cargando" && (
        <div role="status" aria-busy="true" className="mis-datos-cargando">
          <span className="solo-lectores">Cargando tus datos…</span>
          <div className="esqueleto esqueleto-datos" aria-hidden="true" />
        </div>
      )}

      {vista.tipo === "error" && (
        <>
          <h3>Algo se trabó.</h3>
          <p role="alert" className="mensaje-error">
            {vista.mensaje}
          </p>
          <Boton onClick={recargar}>Reintentar</Boton>
        </>
      )}

      {vista.tipo === "ingreso" && <AccesoConCodigo key="ingreso" slug={slug} introduccion={INTRO_INGRESO} aviso={vista.aviso} onSesion={alVerificar} />}

      {vista.tipo === "verificar" && (
        <AccesoConCodigo key="verificar" slug={slug} introduccion={INTRO_VERIFICAR} aviso={vista.aviso} onSesion={alVerificar} canjear={canjearReautenticando} />
      )}

      {vista.tipo === "listo" && (
        <>
          <EditarDatos
            slug={slug}
            datos={vista.datos}
            borrador={borrador}
            onBorrador={setBorrador}
            onDatos={(datos) => setVista({ tipo: "listo", datos })}
            onSinSesion={(aviso) => setVista({ tipo: "ingreso", aviso })}
            onVerificar={(aviso) => setVista({ tipo: "verificar", aviso })}
          />
          <DatosPropios datos={vista.datos} zona={zona} />
          <Boton
            variante="enlace"
            className="mis-datos-borrar"
            onClick={() => {
              setErrorDeBorrado(null);
              setConfirmando(true);
            }}
          >
            Borrar mis datos
          </Boton>
          {confirmando && (
            <BorrarDatos
              slug={slug}
              borrando={borrando}
              error={errorDeBorrado}
              incierto={borradoDudoso}
              onVerificar={alVerificar}
              onConfirmar={() => void borrar()}
              onVolver={() => setConfirmando(false)}
            />
          )}
          <Link to={`/${slug}`} className="ui-enlace-suelto">
            Volver a la página del negocio
          </Link>
        </>
      )}
    </section>
  );
}
