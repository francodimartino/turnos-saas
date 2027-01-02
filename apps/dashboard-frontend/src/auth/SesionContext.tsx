import {
  createContext,
  startTransition,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  cambiarDeSesion,
  contarAvisos,
  contarSesiones,
  escucharOtrasPestanas,
  registrarAlDudar,
  ErrorApi,
  registrarAlCambiarDePersona,
  registrarAlIngresarOtra,
  olvidarUltimaPersona,
  ultimaPersona,
  registrarAlPerderNegocio,
  registrarAlPerderSesion,
  type NegocioPerdido,
} from "../api/cliente";
import {
  cerrarSesion,
  entrarANegocio,
  identificarCuenta,
  listarInvitaciones,
  listarNegocios,
  obtenerSesion,
  type Negocio,
  type Sesion,
} from "../api/auth";
import { reiniciarClavesPendientes } from "../api/idempotencia";
import { fijarNegocio, negocioActivo, olvidarNegocio } from "../api/negocioActivo";
import { anotarPersona } from "../api/personaActiva";
import { atarInvitacionASesion, invitacionConSesion, olvidarInvitacion } from "./invitacionPendiente";

export type PasoMfa = { paso: "enrolar" } | { paso: "verificar"; factorId: string };

export type EstadoSesion =
  | { estado: "cargando" }
  | { estado: "anonima" }
  /** La cuenta tiene varios negocios y todavía no dijo con cuál quiere trabajar. */
  | { estado: "eligiendo" }
  | { estado: "sin_acceso" }
  /** El servidor respondió 429 al cargar: no se sabe quién es, y no es lo mismo que no haber ingresado. */
  | { estado: "limitada"; esperaSeg: number; hasta: number }
  /** No se llegó al servidor al cargar: tampoco es lo mismo que no haber ingresado. */
  | { estado: "sin_conexion" }
  | { estado: "activa"; sesion: Sesion };

export type ResultadoDeEntrar = "ok" | "/mfa/enrolar" | "/mfa/verificar";

interface Resultado {
  /** La cuenta se identificó aunque no haya podido leer la sesión. */
  conCuenta?: boolean;
  estado: EstadoSesion;
  /** `null` si no se pudo leer la lista. */
  negocios: Negocio[] | null;
  factorMfaId: string | null;
}

interface ValorSesion {
  estado: EstadoSesion;
  /** Negocios de la cuenta; `null` si no se pudo leer la lista. */
  negocios: Negocio[] | null;
  /** Paso de MFA pendiente tras el login o al cambiar de negocio (solo en memoria: se pierde al recargar). */
  pasoMfa: PasoMfa | null;
  definirPasoMfa: (paso: PasoMfa | null) => void;
  /** Factor TOTP de la cuenta (lo trae `/auth/sesion` al cargar o recargar): lo necesita la reautenticación. */
  factorMfaId: string | null;
  recordarFactorMfa: (factorId: string | null) => void;
  /** Vuelve a consultar al backend quién es el usuario. Devuelve la sesión o null si no hay un negocio activo. */
  recargar: () => Promise<Sesion | null>;
  /**
   * Pasa a otro negocio sin cerrar sesión. `alEntrar` (la navegación) corre cuando el backend ya aceptó, y se pinta junto con el cambio. Si primero
   * falta el segundo factor devuelve la pantalla a la que hay que ir y anota el negocio en `negocioTrasMfa`.
   */
  entrar: (tenantId: string, alEntrar?: () => void) => Promise<ResultadoDeEntrar>;
  negocioTrasMfa: string | null;
  olvidarNegocioTrasMfa: () => void;
  salir: () => Promise<void>;
}

const Contexto = createContext<ValorSesion | null>(null);

function esError(e: unknown, codigo: string): boolean {
  return e instanceof ErrorApi && e.estado === 403 && e.codigo === codigo;
}

/** ¿Hay una cuenta ingresada, aunque no pueda leer `/auth/sesion`? */
function identificada(): Promise<boolean> {
  return identificarCuenta().then(
    () => true,
    () => false,
  );
}

async function negociosOpcionales(alFallar?: (e: unknown) => void): Promise<Negocio[] | null> {
  try {
    const negocios = await listarNegocios();
    return Array.isArray(negocios) ? negocios : null;
  } catch (e) {
    alFallar?.(e);
    return null;
  }
}

/**
 * El resultado para un error que no dice nada de la sesión: un 429 (sin `Retry-After` se puede reintentar ya) o sin
 * conexión. `null` si es otro.
 */
function sinRespuesta(e: unknown): Resultado | null {
  if (e instanceof ErrorApi && e.codigo === "sin_conexion")
    return { estado: { estado: "sin_conexion" }, negocios: null, factorMfaId: null };
  if (!(e instanceof ErrorApi && e.estado === 429)) return null;
  const esperaSeg = Math.ceil(e.reintentarEnSeg ?? 0);
  return {
    estado: { estado: "limitada", esperaSeg, hasta: Date.now() + esperaSeg * 1000 },
    negocios: null,
    factorMfaId: null,
  };
}

/**
 * Lo que corresponde cuando `/auth/sesion` rechaza: sin sesión, o una cuenta sin ningún negocio. Esta última, si tiene
 * invitaciones por aceptar, no está afuera. Si no se las puede pedir por un tope, por la red o por un fallo del
 * servidor, tampoco se la trata como sin sesión: se avisa y puede reintentar.
 */
async function sinSesionOSinNegocio(): Promise<Resultado> {
  const anonima: Resultado = { estado: { estado: "anonima" }, negocios: null, factorMfaId: null };
  const conInvitaciones: Resultado = { ...anonima, estado: { estado: "sin_acceso" } };
  try {
    return (await listarInvitaciones()).length > 0 ? conInvitaciones : anonima;
  } catch (e) {
    return sinRespuesta(e) ?? (e instanceof ErrorApi && e.estado >= 500 ? conInvitaciones : anonima);
  }
}

/**
 * Arma el estado a partir del backend y deja fijado el negocio de la pestaña. `rechazado` es el negocio al que un
 * pedido acaba de negar el acceso: aunque sea el único de la lista, no se vuelve a entrar.
 *
 * `null` si mientras tanto cambió la sesión: lo averiguado no es de quien está ahora y no se toca nada.
 *
 * Son varias lecturas seguidas: si en el medio otra pestaña ingresó o salió, lo decidido con las anteriores puede ser
 * de otra persona y se lee todo de nuevo. Solo se repite por un aviso nuevo.
 */
async function resolverSesion(rechazado: string | null = null): Promise<Resultado | null> {
  for (;;) {
    const avisos = contarAvisos();
    const resultado = await leerSesion(rechazado);
    if (resultado === null || contarAvisos() === avisos) return resultado;
  }
}

/** Una pasada de `resolverSesion`. */
async function leerSesion(rechazado: string | null): Promise<Resultado | null> {
  const alEmpezar = contarSesiones();
  const cambio = () => contarSesiones() !== alEmpezar;
  let sesion: Sesion;
  try {
    sesion = await obtenerSesion();
  } catch (e) {
    if (cambio()) return null;
    if (esError(e, "negocio_no_disponible")) {
      if (negocioActivo() !== null) {
        // El que recordaba la pestaña ya no sirve (baja, o ingresó otra cuenta): se resuelve sin él.
        olvidarNegocio();
        return leerSesion(rechazado);
      }
      await identificada();
      return cambio() ? null : { estado: { estado: "sin_acceso" }, negocios: [], factorMfaId: null };
    }
    // 401 (sin sesión o refresh vencido) o 403 `mfa_requerida` (sesión aal1 de un owner):
    // en todos los casos no hay sesión de dashboard utilizable. Un 429 o la red caída no dicen nada de la sesión.
    const sinSaber = sinRespuesta(e);
    if (sinSaber !== null) return sinSaber;
    let conCuenta = false;
    let resultado: Resultado = { estado: { estado: "anonima" }, negocios: null, factorMfaId: null };
    if (e instanceof ErrorApi && (e.estado === 401 || e.estado === 403)) {
      // Puede haber una cuenta sin negocio todavía: hace falta saber cuál antes de que pida nada.
      conCuenta = esError(e, "mfa_requerida") || (e.estado === 401 && (await identificada()));
      if (cambio()) return null;
      resultado = await sinSesionOSinNegocio();
    }
    return cambio() ? null : { ...resultado, conCuenta };
  }

  let limite: Resultado | null = null;
  const negocios = await negociosOpcionales((e) => (limite = sinRespuesta(e)));
  if (cambio()) return null;
  const resultado = (estado: EstadoSesion): Resultado => ({ estado, negocios, factorMfaId: sesion.factorMfaId });
  const unico = negocios?.length === 1 ? negocios[0] : undefined;

  if (negocios?.length === 0 || (unico !== undefined && unico.id === rechazado))
    return resultado({ estado: "sin_acceso" });
  if (sesion.tenantId === "") {
    // Sin negocio elegido y sin la lista no hay nada que ofrecer.
    if (limite !== null) return { ...(limite as Resultado), conCuenta: true };
    if (unico === undefined) return resultado({ estado: "eligiendo" });
    fijarNegocio(unico.id);
    try {
      sesion = await obtenerSesion();
    } catch (e) {
      return cambio() ? null : { ...(sinRespuesta(e) ?? resultado({ estado: "anonima" })), conCuenta: true };
    }
    if (cambio()) return null;
    if (sesion.tenantId === "") return resultado({ estado: "eligiendo" });
  }
  fijarNegocio(sesion.tenantId);
  return resultado({ estado: "activa", sesion });
}

export function ProveedorSesion({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<EstadoSesion>({ estado: "cargando" });
  /** El estado recién aplicado: quien recibe un aviso lo lee antes de que React vuelva a pintar y a correr efectos. */
  const estadoAplicado = useRef<EstadoSesion["estado"]>("cargando");
  const definirEstado = useCallback((nuevo: EstadoSesion) => {
    estadoAplicado.current = nuevo.estado;
    setEstado(nuevo);
  }, []);
  const [negocios, setNegocios] = useState<Negocio[] | null>(null);
  const [pasoMfa, definirPaso] = useState<PasoMfa | null>(null);
  const [factorMfaId, recordarFactorMfa] = useState<string | null>(null);
  const [negocioTrasMfa, setNegocioTrasMfa] = useState<string | null>(null);
  const factorRef = useRef<string | null>(null);
  /** Hay un segundo factor a medias: se sabe en el momento, antes de que React vuelva a pintar. */
  const mfaAMedias = useRef(false);
  /** Desde la última limpieza, ¿hubo alguien ingresado en esta pestaña? */
  const huboSesion = useRef(false);

  const anotarSesion = useCallback(() => {
    huboSesion.current = true;
    atarInvitacionASesion();
  }, []);

  const definirPasoMfa = useCallback(
    (paso: PasoMfa | null) => {
      if (paso !== null) anotarSesion();
      if (paso?.paso === "verificar") recordarFactorMfa(paso.factorId);
      mfaAMedias.current = paso !== null;
      definirPaso(paso);
    },
    [anotarSesion],
  );

  /** Guarda el resultado y, si el backend trae el factor TOTP, lo recuerda (así sobrevive a recargar la página). */
  const aplicar = useCallback((r: Resultado) => {
    if (r.factorMfaId !== null) recordarFactorMfa(r.factorMfaId);
    anotarPersona(r.estado.estado === "activa" ? r.estado.sesion : null);
    setNegocios(r.negocios);
    definirEstado(r.estado);
  }, [definirEstado]);

  const aplicarSiSigue = useCallback(
    (r: Resultado | null) => {
      if (r === null) return;
      const { estado } = r.estado;
      // Con una cuenta ingresada, aunque no tenga negocio, al vencer se limpia igual que al salir.
      if (r.conCuenta || estado === "activa" || estado === "eligiendo" || estado === "sin_acceso") anotarSesion();
      aplicar(r);
    },
    [anotarSesion, aplicar],
  );

  useEffect(() => {
    factorRef.current = factorMfaId;
  }, [factorMfaId]);

  const recargar = useCallback(async (): Promise<Sesion | null> => {
    const r = await resolverSesion();
    aplicarSiSigue(r);
    return r?.estado.estado === "activa" ? r.estado.sesion : null;
  }, [aplicarSiSigue]);

  useEffect(() => {
    // Carga inicial: el estado se actualiza cuando responde el backend (en el callback, no dentro del efecto).
    let vigente = true;
    void resolverSesion().then((r) => vigente && aplicarSiSigue(r));
    return () => {
      vigente = false;
    };
  }, [aplicarSiSigue]);

  /** Se terminó o se dejó de lado el segundo factor: no queda nada a medias. */
  const soltarPasoMfa = useCallback(() => {
    mfaAMedias.current = false;
    definirPaso(null);
    setNegocioTrasMfa(null);
  }, []);

  /** Lo que se guarda del negocio anterior fuera de las pantallas. El factor TOTP no: es de la cuenta. */
  const soltarNegocio = useCallback(() => {
    // Mientras se resuelve el negocio nuevo no se muestra el panel (que además se rehace por negocio: `Layout`).
    definirEstado({ estado: "cargando" });
    reiniciarClavesPendientes();
  }, [definirEstado]);

  const entrar = useCallback(
    async (tenantId: string, alEntrar?: () => void): Promise<ResultadoDeEntrar> => {
      const alEmpezar = contarSesiones();
      try {
        await entrarANegocio(tenantId);
      } catch (e) {
        if (esError(e, "mfa_requerida")) {
          // Con un 429 o sin red no se sabe si ya tiene factor: se avisa, en lugar de mandarlo a dar de alta otro.
          const sinSesion = (error: unknown) => {
            if (sinRespuesta(error) !== null) throw error;
            return null;
          };
          const factor = factorRef.current ?? (await obtenerSesion().catch(sinSesion))?.factorMfaId ?? null;
          if (contarSesiones() !== alEmpezar) throw e;
          setNegocioTrasMfa(tenantId);
          definirPasoMfa(factor === null ? { paso: "enrolar" } : { paso: "verificar", factorId: factor });
          return factor === null ? "/mfa/enrolar" : "/mfa/verificar";
        }
        if (esError(e, "negocio_no_disponible")) {
          const lista = await negociosOpcionales();
          setNegocios(lista);
          if (lista?.length === 0) definirEstado({ estado: "sin_acceso" });
        }
        throw e;
      }
      soltarPasoMfa();
      soltarNegocio();
      fijarNegocio(tenantId);
      const resuelta = await resolverSesion();
      if (alEntrar === undefined) aplicarSiSigue(resuelta);
      else
        // El `navegar` de `alEntrar` es una transición del enrutador y React pinta cada transición por separado: van en
        // la misma para que el negocio nuevo no se vea nunca con la pantalla en la que estaba el anterior.
        startTransition(() => {
          alEntrar();
          aplicarSiSigue(resuelta);
        });
      return "ok";
    },
    [aplicarSiSigue, definirPasoMfa, soltarNegocio, soltarPasoMfa, definirEstado],
  );

  useEffect(
    () =>
      registrarAlPerderNegocio(({ codigo, negocio }: NegocioPerdido) => {
        soltarNegocio();
        olvidarNegocio();
        void resolverSesion(codigo === "negocio_no_disponible" ? negocio : null).then(aplicarSiSigue);
      }),
    [aplicarSiSigue, soltarNegocio],
  );

  /** Lo único que se limpia al terminar una sesión, haya salido la persona o haya vencido. */
  const limpiarSesion = useCallback(
    (olvidarLaInvitacion: boolean) => {
      huboSesion.current = false;
      olvidarUltimaPersona();
      anotarPersona(null);
      olvidarNegocio();
      reiniciarClavesPendientes();
      // En una computadora compartida, la próxima cuenta no tiene que retomar la invitación de esta.
      if (olvidarLaInvitacion) olvidarInvitacion();
      soltarPasoMfa();
      recordarFactorMfa(null);
      setNegocios(null);
      definirEstado({ estado: "anonima" });
    },
    [soltarPasoMfa, definirEstado],
  );

  useEffect(
    // Si el refresh falla en cualquier petición, la sesión se da por perdida y RutaProtegida lleva al login. También
    // pasa al cargar sin haber ingresado: ahí la invitación anotada es de quien va a ingresar y se conserva.
    // `ultimaPersona` cubre la sesión que se leyó y venció antes de llegar a aplicarse.
    // Si fue el aviso de otra pestaña, una invitación sin marcar puede ser de quien está ingresando allá: se conserva.
    () =>
      registrarAlPerderSesion((porAviso) =>
        limpiarSesion(invitacionConSesion() || (!porAviso && (huboSesion.current || ultimaPersona() !== null))),
      ),
    [limpiarSesion],
  );

  useEffect(
    // Ingresó otra persona en otra pestaña: no queda nada de la anterior y se carga la sesión que hay ahora.
    () =>
      registrarAlCambiarDePersona((porAviso) => {
        limpiarSesion(invitacionConSesion() || (!porAviso && huboSesion.current));
        definirEstado({ estado: "cargando" });
        void resolverSesion().then(aplicarSiSigue);
      }),
    [limpiarSesion, aplicarSiSigue, definirEstado],
  );

  useEffect(
    // Ingresó otra persona sin que la anterior saliera: lo guardado era de la anterior.
    () =>
      registrarAlIngresarOtra(() => {
        olvidarInvitacion();
        olvidarNegocio();
        reiniciarClavesPendientes();
        recordarFactorMfa(null);
        setNegocios(null);
      }),
    [],
  );

  const olvidarNegocioTrasMfa = useCallback(() => setNegocioTrasMfa(null), []);

  useEffect(
    // Con el segundo factor a medias no queda a la vista nada de una cuenta que quizá ya no es la de las cookies: sin
    // persona leída se vuelve al ingreso; con ella, si no se pudo confirmar, se suelta el paso (y con él la clave).
    // Sin acceso, en cualquiera de los dos casos se vuelve a leer la sesión: su «Cerrar sesión» cerraría la de quien
    // haya ingresado después.
    () =>
      registrarAlDudar((sinPersona) => {
        if (mfaAMedias.current) {
          if (sinPersona) limpiarSesion(invitacionConSesion());
          else soltarPasoMfa();
        } else if (estadoAplicado.current === "sin_acceso") {
          // Con una comprobación pendiente, la lectura nueva la esperaría: se empieza de cero.
          cambiarDeSesion();
          limpiarSesion(invitacionConSesion());
          definirEstado({ estado: "cargando" });
          void resolverSesion().then(aplicarSiSigue);
        }
      }),
    [definirEstado, limpiarSesion, soltarPasoMfa, aplicarSiSigue],
  );

  useEffect(() => escucharOtrasPestanas(), []);

  const salir = useCallback(async () => {
    try {
      await cerrarSesion();
    } finally {
      limpiarSesion(true);
    }
  }, [limpiarSesion]);

  const valor = useMemo(
    () => ({
      estado,
      negocios,
      pasoMfa,
      definirPasoMfa,
      factorMfaId,
      recordarFactorMfa,
      recargar,
      entrar,
      negocioTrasMfa,
      olvidarNegocioTrasMfa,
      salir,
    }),
    [estado, negocios, pasoMfa, definirPasoMfa, factorMfaId, recargar, entrar, negocioTrasMfa, olvidarNegocioTrasMfa, salir],
  );
  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

export function useSesion(): ValorSesion {
  const v = useContext(Contexto);
  if (!v) throw new Error("useSesion fuera de ProveedorSesion");
  return v;
}
