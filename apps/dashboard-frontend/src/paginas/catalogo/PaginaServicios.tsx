import { useState, type FormEvent } from "react";
import {
  borrarServicio,
  crearServicio,
  listarServicios,
  modificarServicio,
  type DatosServicio,
  type Servicio,
} from "../../api/catalogo";
import { BotonBorrar } from "../../compartido/BotonBorrar";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { formatearDinero } from "../../compartido/formato";
import { TablaTarjetas } from "../../compartido/TablaTarjetas";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";

const REGLAS_ERROR = [
  [/duraci/i, "duration_minutes"],
  [/precio/i, "price"],
] as const;

interface PropsFormulario {
  inicial: Servicio | null;
  alGuardar: () => void;
  alCancelar: () => void;
}

function FormularioServicio({ inicial, alGuardar, alCancelar }: PropsFormulario) {
  const [nombre, setNombre] = useState(inicial?.name ?? "");
  const [duracion, setDuracion] = useState(inicial ? String(inicial.duration_minutes) : "");
  const [precio, setPrecio] = useState(inicial ? String(inicial.price) : "");
  const [activo, setActivo] = useState(inicial?.is_active ?? true);
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [enviando, setEnviando] = useState(false);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    const campos: Record<string, string> = {};
    const minutos = Number(duracion);
    const precioNormalizado = precio.trim().replace(",", ".");
    if (nombre.trim() === "") campos["name"] = "Ingresá el nombre del servicio";
    if (!/^\d+$/.test(duracion.trim()) || minutos < 1) campos["duration_minutes"] = "Ingresá una duración en minutos (entero mayor a 0)";
    if (!/^\d+(\.\d{1,2})?$/.test(precioNormalizado)) campos["price"] = "Ingresá un precio válido (por ejemplo 15000 o 15000,50)";
    if (Object.keys(campos).length > 0) {
      setErrores({ campos, general: null });
      return;
    }
    const datos: DatosServicio = {
      name: nombre.trim(),
      duration_minutes: minutos,
      price: precioNormalizado,
      is_active: activo,
    };
    setErrores(SIN_ERRORES);
    setEnviando(true);
    try {
      if (inicial) await modificarServicio(inicial.id, datos);
      else await crearServicio(datos);
      alGuardar();
    } catch (err) {
      setErrores(erroresDeApi(err, { reglas: REGLAS_ERROR }));
      setEnviando(false);
    }
  }

  return (
    <form className="ui-tarjeta gestion-tarjeta gestion-formulario" aria-label={inicial ? "Editar servicio" : "Nuevo servicio"} onSubmit={(e) => void enviar(e)} noValidate>
      <div className="campo">
        <Campo etiqueta="Nombre" error={errores.campos["name"]} value={nombre} maxLength={200} onChange={(e) => setNombre(e.target.value)} />
      </div>
      <div className="campo">
        <Campo
          etiqueta="Duración (minutos)"
          error={errores.campos["duration_minutes"]}
          inputMode="numeric"
          value={duracion}
          onChange={(e) => setDuracion(e.target.value)}
        />
      </div>
      <div className="campo">
        <Campo etiqueta="Precio (ARS)" error={errores.campos["price"]} inputMode="decimal" value={precio} onChange={(e) => setPrecio(e.target.value)} />
      </div>
      <label className="casilla">
        <input type="checkbox" checked={activo} onChange={(e) => setActivo(e.target.checked)} />
        Activo (se ofrece a los clientes)
      </label>
      {errores.general && <p role="alert">{errores.general}</p>}
      <div className="gestion-botones">
        <Boton type="submit" disabled={enviando}>
          Guardar
        </Boton>
        <Boton variante="secundario" onClick={alCancelar}>
          Cancelar
        </Boton>
      </div>
    </form>
  );
}

export function PaginaServicios() {
  const puedeEditar = usePermiso("edit_prices");
  const { carga, recargar } = useCarga(listarServicios);
  const [editando, setEditando] = useState<Servicio | "nuevo" | null>(null);

  function guardado() {
    setEditando(null);
    recargar();
  }

  return (
    <section className="gestion">
      <h1>Servicios</h1>
      {!puedeEditar && (
        <p className="gestion-nota">Solo podés ver los servicios: modificar precios requiere un permiso que tu usuario no tiene.</p>
      )}
      <EstadoDeCarga carga={carga} reintentar={recargar}>
        {(servicios) => (
          <div className="gestion-bloques">
            {servicios.length === 0 ? (
              <EstadoVacio titulo="Todavía no cargaste servicios." />
            ) : (
              <TablaTarjetas
                columnas={["Nombre", "Duración", "Precio", "Estado", ...(puedeEditar ? ["Acciones"] : [])]}
                conAcciones={puedeEditar}
                filas={servicios.map((s) => ({
                  clave: s.id,
                  celdas: [
                    <span className="gestion-titulo-fila">{s.name}</span>,
                    <span className="gestion-cifra">{s.duration_minutes} min</span>,
                    <span className="gestion-cifra">{formatearDinero(s.price)}</span>,
                    <Pastilla tono={s.is_active ? "exito" : "neutro"}>{s.is_active ? "Activo" : "Inactivo"}</Pastilla>,
                    ...(puedeEditar
                      ? [
                          <>
                            <Boton variante="secundario" onClick={() => setEditando(s)}>
                              Editar {s.name}
                            </Boton>
                            <BotonBorrar nombre={s.name} borrar={() => borrarServicio(s.id)} alBorrar={recargar} />
                          </>,
                        ]
                      : []),
                  ],
                }))}
              />
            )}
            {puedeEditar && editando === null && (
              <Boton className="gestion-principal" onClick={() => setEditando("nuevo")}>
                Nuevo servicio
              </Boton>
            )}
            {puedeEditar && editando !== null && (
              <FormularioServicio
                key={editando === "nuevo" ? "nuevo" : editando.id}
                inicial={editando === "nuevo" ? null : editando}
                alGuardar={guardado}
                alCancelar={() => setEditando(null)}
              />
            )}
          </div>
        )}
      </EstadoDeCarga>
    </section>
  );
}
