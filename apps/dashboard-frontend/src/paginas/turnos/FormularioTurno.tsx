import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ErrorApi } from "../../api/cliente";
import { leerAgenda } from "../../api/agenda";
import { crearTurno } from "../../api/turnos";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { localAIso } from "../../compartido/formato";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { Boton } from "../../compartido/ui/Boton";
import { Hoja } from "../../compartido/ui/Hoja";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { nombreCliente, type Base } from "./base";
import { esIncierto, MENSAJE_HORARIO_OCUPADO } from "../../compartido/turnos/errores";

interface Props {
  base: Base;
  alCambiar: AlCambiar;
  abierto: boolean;
  alAbrir: () => void;
  alCerrar: () => void;
  aviso: ReactNode;
}

/**
 * Alta de un turno por el negocio (nace confirmado y dura lo que dura el servicio): el botón y su hoja. Lo escrito se
 * conserva al cerrarla, y repetir lo mismo lleva la misma clave de idempotencia: no se crea dos veces.
 */
export function FormularioTurno({ base, alCambiar, abierto, alAbrir, alCerrar, aviso }: Props) {
  const [busqueda, setBusqueda] = useState("");
  const [clienteId, setClienteId] = useState("");
  const [servicioId, setServicioId] = useState("");
  const [profesionalId, setProfesionalId] = useState("");
  const [inicio, setInicio] = useState("");
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [trabajando, setTrabajando] = useState(false);
  const [creado, setCreado] = useState(false);
  // El día del turno que se mandó y quedó sin respuesta.
  const [sinSaber, setSinSaber] = useState<string | null>(null);
  const abiertoAhora = useRef(abierto);
  useEffect(() => {
    abiertoAhora.current = abierto;
  }, [abierto]);

  const texto = busqueda.trim().toLowerCase();
  const clientes = base.clientes.filter(
    (c) =>
      !c.sin_cliente_identificable &&
      (texto === "" || `${c.name ?? ""} ${c.phone ?? ""}`.toLowerCase().includes(texto)),
  );
  const servicios = base.servicios.filter((s) => s.is_active);
  const profesionales = base.profesionales.filter(
    (p) => p.is_active && servicioId !== "" && base.ofrece[p.id]?.includes(servicioId),
  );

  function elegirServicio(id: string) {
    setServicioId(id);
    if (profesionalId && !base.ofrece[profesionalId]?.includes(id)) setProfesionalId("");
  }

  async function enviar(ev: FormEvent) {
    ev.preventDefault();
    setCreado(false);
    const faltantes: Record<string, string> = {};
    if (!clienteId) faltantes["end_customer_id"] = "Elegí un cliente";
    if (!servicioId) faltantes["service_id"] = "Elegí un servicio";
    if (!profesionalId) faltantes["professional_id"] = "Elegí un profesional que haga ese servicio";
    if (!inicio) faltantes["start_at"] = "Indicá el día y la hora";
    if (Object.keys(faltantes).length > 0) {
      setErrores({ campos: faltantes, general: null });
      return;
    }
    setTrabajando(true);
    setErrores(SIN_ERRORES);
    try {
      const r = await crearTurno({
        end_customer_id: clienteId,
        service_id: servicioId,
        professional_id: profesionalId,
        start_at: localAIso(inicio),
      });
      setInicio("");
      // Si se cerró mientras guardaba, al reabrir no se anuncia un turno anterior.
      setCreado(abiertoAhora.current);
      alCambiar(r);
    } catch (e) {
      // Pudo haberse creado: antes de repetirlo se mira la agenda.
      if (esIncierto(e)) setSinSaber(inicio.slice(0, 10));
      else if (e instanceof ErrorApi && e.codigo === "horario_ocupado") {
        setErrores({ campos: { start_at: MENSAJE_HORARIO_OCUPADO }, general: null });
      } else setErrores(erroresDeApi(e));
    } finally {
      setTrabajando(false);
    }
  }

  return (
    <>
      <Boton onClick={alAbrir}>Nuevo turno</Boton>
      {abierto && (
        <Hoja
          titulo="Nuevo turno"
          bloqueada={trabajando}
          alCerrar={() => {
            setCreado(false);
            alCerrar();
          }}
        >
          {aviso}
          <section aria-label="Crear turno">
          <form className="formulario" onSubmit={(ev) => void enviar(ev)} noValidate>
            <label>
              Buscar cliente
              <input type="search" value={busqueda} onChange={(e) => setBusqueda(e.target.value)} />
            </label>
            <Campo etiqueta="Cliente" error={errores.campos["end_customer_id"]}>
              {(a) => (
                <select {...a} value={clienteId} onChange={(e) => setClienteId(e.target.value)}>
                  <option value="">Elegí un cliente</option>
                  {clientes.map((c) => (
                    <option key={c.id} value={c.id}>
                      {nombreCliente(c)}
                    </option>
                  ))}
                </select>
              )}
            </Campo>
            <Campo etiqueta="Servicio" error={errores.campos["service_id"]}>
              {(a) => (
                <select {...a} value={servicioId} onChange={(e) => elegirServicio(e.target.value)}>
                  <option value="">Elegí un servicio</option>
                  {servicios.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.duration_minutes} min)
                    </option>
                  ))}
                </select>
              )}
            </Campo>
            <Campo
              etiqueta="Profesional"
              error={errores.campos["professional_id"]}
              {...(servicioId === "" ? { ayuda: "Primero elegí el servicio: solo se listan quienes lo hacen." } : {})}
            >
              {(a) => (
                <select {...a} value={profesionalId} onChange={(e) => setProfesionalId(e.target.value)}>
                  <option value="">Elegí un profesional</option>
                  {profesionales.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              )}
            </Campo>
            <Campo etiqueta="Día y hora (Buenos Aires)" error={errores.campos["start_at"]}>
              {(a) => <input {...a} type="datetime-local" value={inicio} onChange={(e) => setInicio(e.target.value)} />}
            </Campo>
            {errores.general && <p role="alert">{errores.general}</p>}
            {creado && <p role="status">Turno creado.</p>}
            <div>
              <Boton type="submit" disabled={trabajando}>
                {trabajando ? "Guardando…" : "Crear turno"}
              </Boton>
            </div>
          </form>
          </section>
        </Hoja>
      )}
      {sinSaber !== null && (
        <NoSabemosSiSeGuardo
          alVer={() => leerAgenda(sinSaber)}
          alVisto={() => {
            setSinSaber(null);
            alCerrar();
            alCambiar(undefined);
          }}
        />
      )}
    </>
  );
}
