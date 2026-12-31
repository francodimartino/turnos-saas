import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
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
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { useSinSaber } from "../../compartido/useSinSaber";
import { CargaDeSeccion, SinPermiso } from "../../compartido/EstadosDeSeccion";
import { FormularioDeSeccion } from "../../compartido/FormularioDeSeccion";
import { HojaDeConfirmacion } from "../../compartido/HojaDeConfirmacion";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { useListaYFormulario } from "../../compartido/useListaYFormulario";
import { useEsOwner, usePermiso } from "../../compartido/usePermiso";
import "../../compartido/ajustes.css";
import "../../compartido/listas.css";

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
}

function FormularioProfesional({ inicial, puedeEditar, aviso, alLimpiarAviso, alCambiar, alBorrar, alVolver }: PropsFormulario) {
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
  const [borrando, setBorrando] = useState(false);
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

  async function enviar(e: FormEvent) {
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
    const datos: Omit<DatosProfesional, "tenant_user_id"> & Partial<Pick<DatosProfesional, "tenant_user_id">> = {
      name: nombre.trim(),
      // Para quien no es owner la clave ni se envía: así el resto de los campos se edita sin tocar el vínculo.
      ...(soyOwner ? { tenant_user_id: usuario.trim() === "" ? null : usuario.trim() } : {}),
      is_active: activo,
    };
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      let id = registro?.id;
      if (registro === null) {
        const creado = await crearProfesional(datos);
        id = creado.id;
        setRegistro({ ...creado, name: datos.name });
      } else if (datosCambiados || pendientes.length === 0) {
        await modificarProfesional(registro.id, datos);
        setRegistro({ ...registro, name: datos.name });
      }
      setBase({ nombre: datos.name, usuario: usuario.trim(), activo });
      setNombre(datos.name);
      // Cada servicio se guarda aparte: lo que ya salió no se vuelve a mandar si el siguiente falla.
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
      setGuardado(true);
    } catch (err) {
      if (duda.preguntar(err, listarProfesionales, verLaLista)) {
        setEnviando(false);
        return;
      }
      setErrores(erroresDeApi(err, { reglas: [[/cuenta de staff/i, "tenant_user_id"]] }));
    }
    setEnviando(false);
    alCambiar();
    enfocar();
  }

  async function borrar(id: string) {
    try {
      await borrarProfesional(id);
    } catch (err) {
      if (!duda.preguntar(err, listarProfesionales, verLaLista)) return erroresDeApi(err).general;
      setBorrando(false);
      return null;
    }
    alCambiar();
    if (abierto.current) alBorrar();
    return null;
  }

  return (
    <FormularioDeSeccion seccion="Profesionales" titulo={registro?.name ?? "Nuevo profesional"} alVolver={alVolver}>
      <AvisoDeCambios hayCambios={hayCambios} />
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
        <button type="button" className="ajustes-enlace" disabled={enviando} onClick={() => setBorrando(true)}>
          Eliminar profesional
        </button>
      )}
      {duda.hoja}
      {borrando && registro && (
        <HojaDeConfirmacion
          titulo={`¿Eliminar ${registro.name}?`}
          confirmar="Sí, eliminar"
          alConfirmar={() => borrar(registro.id)}
          alCerrar={() => setBorrando(false)}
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
                          <small>
                            {p.tenant_user_id ? "Usuario vinculado" : "Sin usuario"}
                            {p.is_active ? "" : " · inactivo"}
                          </small>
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
