import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  asignarServicio,
  borrarProfesional,
  crearProfesional,
  listarProfesionales,
  listarServicios,
  modificarProfesional,
  quitarServicio,
  serviciosDeProfesional,
  type DatosProfesional,
  type Profesional,
} from "../../api/catalogo";
import { PanelCalendar } from "../calendar/PanelCalendar";
import { avisoDeResultado, type AvisoCalendar } from "../calendar/resultados";
import { ErrorApi } from "../../api/cliente";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { rutaDePasar } from "../../compartido/bajas/BajaTerminada";
import { turnos } from "../../compartido/bajas/textos";
import { usePuedeResolver } from "../../compartido/bajas/usePuedeResolver";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { useSinSaber } from "../../compartido/useSinSaber";
import { CargaDeSeccion, SinPermiso } from "../../compartido/EstadosDeSeccion";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { pedirSalida } from "../../compartido/salidas";
import { Boton } from "../../compartido/ui/Boton";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useListaYFormulario } from "../../compartido/useListaYFormulario";
import { useEsOwner, usePermiso } from "../../compartido/usePermiso";
import "../../compartido/ajustes.css";
import "../../compartido/listas.css";
import "../../compartido/bajas/bajas.css";
import { HojaBajaProfesional } from "./HojaBajaProfesional";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Qué hace un profesional: el modo de confirmación por servicio (sin entrada: no lo hace). */
type Modos = Record<string, string>;
interface QueHace {
  guardado: Modos;
  elegido: Modos;
}

const MODOS = [
  ["auto", "Se confirma solo"],
  ["approval", "Lo apruebo yo"],
] as const;

interface PropsQueHace {
  profesionalId: string;
  queHace: QueHace | null;
  alCargar: (modos: Modos) => void;
  alElegir: (servicioId: string, modo: string | null) => void;
  puedeEditar: boolean;
}

/** Una casilla por servicio y, marcada, cómo se confirma. `deposit` no se ofrece en el piloto. */
function TarjetaQueHace({ profesionalId, queHace, alCargar, alElegir, puedeEditar }: PropsQueHace) {
  const cargar = useCallback(
    () => Promise.all([listarServicios(), serviciosDeProfesional(profesionalId)]),
    [profesionalId],
  );
  const { carga, recargar } = useCarga(cargar);
  const [tarjeta, enfocar] = useFocoEnError<HTMLDivElement>();
  const falta = queHace === null;
  useEffect(() => {
    if (carga.estado === "lista" && falta) alCargar(Object.fromEntries(carga.datos[1].map((a) => [a.service_id, a.confirmation_mode])));
  }, [carga, falta, alCargar]);

  return (
    <div ref={tarjeta} className="ajustes-tarjeta" role="group" aria-label="Qué hace">
      <h2 tabIndex={-1}>Qué hace</h2>
      <CargaDeSeccion
        carga={carga}
        que="los servicios"
        reintentar={() => {
          recargar();
          enfocar("h2");
        }}
      >
        {([servicios]) =>
          servicios.length === 0 ? (
            <p>Primero cargá servicios en la sección Servicios.</p>
          ) : (
            servicios.map((s) => {
              const modo = queHace?.elegido[s.id];
              return (
                <div key={s.id} className="lista-servicio">
                  <label className="ui-casilla lista-casilla">
                    <input
                      type="checkbox"
                      checked={modo !== undefined}
                      disabled={!puedeEditar || falta}
                      onChange={(e) => alElegir(s.id, e.target.checked ? "auto" : null)}
                    />
                    {s.name}
                  </label>
                  {modo !== undefined && (
                    <div className="lista-opciones" role="radiogroup" aria-label={`Cómo se confirma ${s.name}`}>
                      {MODOS.map(([valor, texto]) => (
                        <label key={valor} className="ui-casilla lista-opcion">
                          <input
                            type="radio"
                            name={`modo-${s.id}`}
                            checked={modo === valor}
                            disabled={!puedeEditar}
                            onChange={() => alElegir(s.id, valor)}
                          />
                          {texto}
                        </label>
                      ))}
                      {modo === "deposit" && (
                        <label className="ui-casilla lista-opcion">
                          <input type="radio" checked disabled readOnly />
                          Con seña (no disponible)
                        </label>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )
        }
      </CargaDeSeccion>
    </div>
  );
}

const escritoDe = (p: Profesional | null) => ({
  nombre: p?.name ?? "",
  usuario: p?.tenant_user_id ?? "",
  activo: p?.is_active ?? true,
});

interface PropsFormulario {
  inicial: Profesional | null;
  puedeEditar: boolean;
  aviso: AvisoCalendar | null;
  alLimpiarAviso: () => void;
  alCambiar: () => void;
  alBorrar: () => void;
  alVolver: () => void;
  /** Cierra la hoja de "Listo" y deja el foco en la fila. */
  alTerminarBaja: () => void;
}

function FormularioProfesional({ inicial, puedeEditar, aviso, alLimpiarAviso, alCambiar, alBorrar, alVolver, alTerminarBaja }: PropsFormulario) {
  // Lo último guardado: contra esto se compara para saber si hay cambios.
  const [registro, setRegistro] = useState(inicial);
  const [base, setBase] = useState(() => escritoDe(inicial));
  const [nombre, setNombre] = useState(base.nombre);
  const [usuario, setUsuario] = useState(base.usuario);
  const [activo, setActivo] = useState(base.activo);
  const [queHace, setQueHace] = useState<QueHace | null>(null);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);
  const [guardado, setGuardado] = useState(false);
  /** La hoja de baja abierta: por destildar "Activo" o por "Eliminar profesional". */
  const [baja, setBaja] = useState<"inactivar" | "eliminar" | null>(null);
  const puedeResolver = usePuedeResolver();
  const navegar = useNavigate();
  const [formulario, enfocar] = useFocoEnError<HTMLFormElement>();
  const duda = useSinSaber();
  const verLaLista = () => {
    alCambiar();
    alBorrar();
  };
  // Vincular una cuenta de staff es solo del owner (el backend responde 403 `no_es_owner` a cualquier otro).
  const soyOwner = useEsOwner();
  // Una respuesta que llega con el formulario ya cerrado no mueve nada en la pantalla.
  const abierto = useRef(true);
  useEffect(() => {
    abierto.current = true;
    return () => {
      abierto.current = false;
    };
  }, []);

  const pendientes = queHace
    ? [...new Set([...Object.keys(queHace.guardado), ...Object.keys(queHace.elegido)])].filter(
        (id) => queHace.guardado[id] !== queHace.elegido[id],
      )
    : [];
  const datosCambiados =
    nombre.trim() !== base.nombre.trim() || (soyOwner && usuario.trim() !== base.usuario) || activo !== base.activo;
  const hayCambios = puedeEditar && (datosCambiados || pendientes.length > 0);

  const alCargar = useCallback((modos: Modos) => setQueHace({ guardado: modos, elegido: modos }), []);

  function alElegir(servicioId: string, modo: string | null) {
    setGuardado(false);
    setQueHace((actual) => {
      if (actual === null) return actual;
      const elegido = { ...actual.elegido };
      if (modo === null) delete elegido[servicioId];
      else elegido[servicioId] = modo;
      return { ...actual, elegido };
    });
  }

  function descartar() {
    setNombre(base.nombre);
    setUsuario(base.usuario);
    setActivo(base.activo);
    setQueHace((actual) => actual && { ...actual, elegido: actual.guardado });
  }

  function enviar(e: FormEvent) {
    e.preventDefault();
    setGuardado(false);
    alLimpiarAviso();
    const campos: Record<string, string> = {};
    if (nombre.trim() === "") campos["name"] = "Ingresá el nombre del profesional";
    if (soyOwner && usuario.trim() !== "" && !UUID.test(usuario.trim())) campos["tenant_user_id"] = "El identificador de usuario no tiene un formato válido";
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      enfocar();
      return;
    }
    setErrores(SIN_ERRORES);
    // Dejar de atender se confirma antes: la hoja dice cuántos turnos quedan.
    if (registro !== null && base.activo && !activo) setBaja("inactivar");
    else void guardar();
  }

  /**
   * Guarda el formulario. Con `deBaja`, primero los servicios y al final los datos: si algo se rechaza, la persona
   * sigue activa. Devuelve si salió bien o el mensaje de un rechazo.
   */
  async function guardar(deBaja = false): Promise<{ ok: boolean; error: string | null }> {
    const datos: Omit<DatosProfesional, "tenant_user_id"> & Partial<Pick<DatosProfesional, "tenant_user_id">> = {
      name: nombre.trim(),
      // Para quien no es owner la clave ni se envía: así el resto de los campos se edita sin tocar el vínculo.
      ...(soyOwner ? { tenant_user_id: usuario.trim() === "" ? null : usuario.trim() } : {}),
      is_active: activo && baja !== "eliminar",
    };
    setEnviando(true);
    try {
      let id = registro?.id;
      const guardarDatos = async () => {
        if (registro === null) {
          const creado = await crearProfesional(datos);
          id = creado.id;
          setRegistro({ ...creado, name: datos.name });
        } else if (datosCambiados || pendientes.length === 0) {
          await modificarProfesional(registro.id, datos);
          setRegistro({ ...registro, name: datos.name, is_active: datos.is_active });
        }
        setBase({ nombre: datos.name, usuario: usuario.trim(), activo: datos.is_active });
        setNombre(datos.name);
      };
      // Cada servicio se guarda aparte: lo que ya salió no se vuelve a mandar si el siguiente falla.
      const guardarServicios = async () => {
        for (const servicioId of pendientes) {
          const modo = queHace?.elegido[servicioId];
          if (modo === undefined) await quitarServicio(id as string, servicioId);
          else if (modo === "auto" || modo === "approval") await asignarServicio(id as string, servicioId, modo);
          setQueHace((actual) => {
            if (actual === null) return actual;
            const nuevo = { ...actual.guardado };
            if (modo === undefined) delete nuevo[servicioId];
            else nuevo[servicioId] = modo;
            return { ...actual, guardado: nuevo };
          });
        }
      };
      for (const paso of deBaja ? [guardarServicios, guardarDatos] : [guardarDatos, guardarServicios]) await paso();
      if (!deBaja) setGuardado(true);
    } catch (err) {
      if (duda.preguntar(err, listarProfesionales, verLaLista)) {
        setEnviando(false);
        setBaja(null);
        return { ok: false, error: null };
      }
      const rechazo = erroresDeApi(err, { reglas: [[/cuenta de staff/i, "tenant_user_id"]] });
      setEnviando(false);
      alCambiar();
      if (deBaja) return { ok: false, error: rechazo.general ?? Object.values(rechazo.campos).join(" ") };
      setErrores(rechazo);
      enfocar();
      return { ok: false, error: null };
    }
    setEnviando(false);
    alCambiar();
    if (!deBaja) enfocar();
    return { ok: true, error: null };
  }

  /** La deja inactiva con lo que ya está guardado, sin tocar el resto del formulario. */
  async function inactivar(id: string): Promise<{ ok: boolean; error: string | null }> {
    try {
      if (registro?.is_active !== false) await modificarProfesional(id, { is_active: false });
    } catch (err) {
      if (duda.preguntar(err, listarProfesionales, verLaLista)) {
        setBaja(null);
        return { ok: false, error: null };
      }
      return { ok: false, error: erroresDeApi(err).general };
    }
    setRegistro((r) => r && { ...r, is_active: false });
    setBase((b) => ({ ...b, activo: false }));
    setActivo(false);
    alCambiar();
    return { ok: true, error: null };
  }

  /** `"en_uso"`: tiene historial, horarios o servicios y no se puede borrar. */
  async function eliminar(id: string): Promise<"borrado" | "en_uso" | { error: string | null }> {
    try {
      await borrarProfesional(id);
    } catch (err) {
      if (err instanceof ErrorApi && err.codigo === "en_uso") return "en_uso";
      if (!duda.preguntar(err, listarProfesionales, verLaLista)) return { error: erroresDeApi(err).general };
      setBaja(null);
      return { error: null };
    }
    alCambiar();
    if (abierto.current) alBorrar();
    return "borrado";
  }

  const sinResolver = registro !== null && !registro.is_active ? (registro.turnos_sin_resolver ?? 0) : 0;

  return (
    <FormularioDeSeccion seccion="Profesionales" titulo={registro?.name ?? "Nuevo profesional"} alVolver={alVolver}>
      <AvisoDeCambios hayCambios={hayCambios} />
      {registro && sinResolver > 0 && (
        <div className="ajustes-tarjeta bajas-pendientes">
          <h2>{turnos(sinResolver)} sin resolver</h2>
          {puedeResolver && <Boton onClick={() => pedirSalida(() => void navegar(rutaDePasar(registro.id)))}>Resolver turnos</Boton>}
        </div>
      )}
      <form ref={formulario} aria-label={registro ? "Editar profesional" : "Nuevo profesional"} onSubmit={(e) => void enviar(e)} onChange={() => setGuardado(false)} noValidate>
        <fieldset className="ajustes-tarjeta" disabled={!puedeEditar || enviando}>
          <h2>Datos</h2>
          <Campo etiqueta="Nombre" error={errores.campos["name"]}>
            {(a) => <input {...a} value={nombre} maxLength={200} onChange={(e) => setNombre(e.target.value)} />}
          </Campo>
          {soyOwner && (
            <Campo
              etiqueta="Usuario vinculado (opcional)"
              ayuda="Identificador de la cuenta de staff que atiende con este perfil. Dejalo vacío si no tiene cuenta."
              error={errores.campos["tenant_user_id"]}
            >
              {(a) => <input {...a} value={usuario} onChange={(e) => setUsuario(e.target.value)} />}
            </Campo>
          )}
          <label className="ui-casilla lista-casilla">
            <input type="checkbox" checked={activo} onChange={(e) => setActivo(e.target.checked)} />
            Activo (recibe turnos)
          </label>
        </fieldset>
        {registro && (
          <TarjetaQueHace
            profesionalId={registro.id}
            queHace={queHace}
            alCargar={alCargar}
            alElegir={alElegir}
            puedeEditar={puedeEditar && !enviando}
          />
        )}
        {registro && (
          <PanelCalendar profesional={registro} aviso={aviso} alLimpiarAviso={alLimpiarAviso} alDescartarCambios={descartar} />
        )}
        {errores.general && (
          <p data-resultado tabIndex={-1} role="alert" className="lista-error">
            {errores.general}
          </p>
        )}
        {guardado && (
          <p data-resultado tabIndex={-1} role="status">
            Guardado
          </p>
        )}
        {puedeEditar && (
          <button type="submit" className="ajustes-guardar" disabled={enviando}>
            {enviando ? "Guardando…" : "Guardar"}
          </button>
        )}
      </form>
      {puedeEditar && registro && (
        <button type="button" className="ajustes-enlace" disabled={enviando} onClick={() => setBaja("eliminar")}>
          Eliminar profesional
        </button>
      )}
      {duda.hoja}
      {baja !== null && registro && (
        <HojaBajaProfesional
          modo={baja}
          profesional={registro}
          guardarBaja={() => guardar(true)}
          inactivar={() => inactivar(registro.id)}
          eliminar={() => eliminar(registro.id)}
          alCerrar={() => setBaja(null)}
          alTerminar={alTerminarBaja}
        />
      )}
    </FormularioDeSeccion>
  );
}

export function PaginaProfesionales() {
  const puedeEditar = usePermiso("manage_staff");
  const { carga, recargar } = useCarga(listarProfesionales);
  const { contenedor, ...lista } = useListaYFormulario();
  // Se guarda lo que se abrió: recargar la lista no cambia ni cierra el formulario.
  const [inicial, setInicial] = useState<Profesional | null>(null);
  // Vuelta de Google (redirect del backend o página de callback): `?google_calendar=<resultado>&profesional=<id>`.
  const [consulta, setConsulta] = useSearchParams();
  const resultado = consulta.get("google_calendar");
  const aviso = resultado === null ? null : avisoDeResultado(resultado);
  const deVuelta =
    resultado !== null && carga.estado === "lista"
      ? carga.datos.find((p) => p.id === consulta.get("profesional"))
      : undefined;
  // Al volver de Google se abre, una sola vez, la ficha del profesional que se estaba conectando.
  const [abiertaDeVuelta, setAbiertaDeVuelta] = useState<string | null>(null);
  if (deVuelta !== undefined && abiertaDeVuelta !== deVuelta.id) {
    setAbiertaDeVuelta(deVuelta.id);
    setInicial(deVuelta);
    lista.abrir(deVuelta.id);
  }

  function limpiarAviso() {
    if (resultado !== null) setConsulta({}, { replace: true });
  }

  function abrir(id: string, profesional: Profesional | null) {
    limpiarAviso();
    setInicial(profesional);
    lista.abrir(id);
  }

  function volver(destino?: string) {
    limpiarAviso();
    lista.volver(destino);
  }

  return (
    <div ref={contenedor}>
      {lista.abierto !== null ? (
        <FormularioProfesional
          key={lista.abierto}
          inicial={inicial}
          puedeEditar={puedeEditar}
          aviso={lista.abierto === consulta.get("profesional") ? aviso : null}
          alLimpiarAviso={limpiarAviso}
          alCambiar={recargar}
          alBorrar={() => volver("h1")}
          alVolver={() => volver()}
          alTerminarBaja={() => volver()}
        />
      ) : (
        <section className="lista">
          <div className="lista-cabecera">
            <h1 tabIndex={-1}>Profesionales</h1>
            {puedeEditar && carga.estado === "lista" && (
              <Boton data-fila="nuevo" onClick={() => abrir("nuevo", null)}>
                Nuevo profesional
              </Boton>
            )}
          </div>
          {!puedeEditar && <SinPermiso />}
          {aviso && deVuelta === undefined && carga.estado !== "cargando" && (
            <div className="ajustes-pila">
              <p role={aviso.tipo === "exito" ? "status" : "alert"} className={aviso.tipo === "exito" ? undefined : "lista-error"}>
                {aviso.texto}
              </p>
              <Boton
                variante="contorno"
                onClick={() => {
                  limpiarAviso();
                  lista.enfocar("h1");
                }}
              >
                Cerrar aviso
              </Boton>
            </div>
          )}
          <CargaDeSeccion
            carga={carga}
            que="los profesionales"
            reintentar={() => {
              recargar();
              lista.enfocar("h1");
            }}
          >
            {(profesionales) =>
              profesionales.length === 0 ? (
                <p className="lista-vacio">Sumá a quien atiende.</p>
              ) : (
                <ul className="lista-filas">
                  {profesionales.map((p) => (
                    <li key={p.id}>
                      <button type="button" className="lista-fila" data-fila={p.id} onClick={() => abrir(p.id, p)}>
                        <span className="lista-textos">
                          <strong>{p.name}</strong>
                          {!p.is_active && (p.turnos_sin_resolver ?? 0) > 0 ? (
                            <small>
                              Inactivo · <Pastilla tono="alerta" className="bajas-pastilla">{turnos(p.turnos_sin_resolver ?? 0)} sin resolver</Pastilla>
                            </small>
                          ) : (
                            <small>
                              {p.tenant_user_id ? "Usuario vinculado" : "Sin usuario"}
                              {p.is_active ? "" : " · inactivo"}
                            </small>
                          )}
                        </span>
                        <span aria-hidden="true">›</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )
            }
          </CargaDeSeccion>
        </section>
      )}
    </div>
  );
}
