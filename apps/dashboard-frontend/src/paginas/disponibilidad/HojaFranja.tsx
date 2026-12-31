import { useEffect, useState, type FormEvent } from "react";
import { HojaDePregunta } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/ui/Campo";
import { Hoja } from "../../compartido/ui/Hoja";
import { Select } from "../../compartido/ui/Select";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { DIAS, ORDEN_SEMANA, type Franja } from "./franjas";

interface Props {
  franja: Franja;
  /** Una franja que todavía no está en la semana: no hay qué quitar. */
  nueva: boolean;
  /** Lo que el servidor rechazó de esta franja al guardar, por campo. */
  erroresDelServidor: Record<string, string>;
  alListo: (franja: Franja) => void;
  alQuitar: () => void;
  alCerrar: () => void;
  /** Avisa si hay algo escrito sin pasar a la semana, para preguntar también al irse de la pantalla. */
  alCambiar: (hayCambios: boolean) => void;
}

/** Una franja: "Desde", "Hasta", el día y "Quitar". Nada se manda al servidor hasta "Guardar horarios". */
export function HojaFranja({ franja, nueva, erroresDelServidor, alListo, alQuitar, alCerrar, alCambiar }: Props) {
  const [dia, setDia] = useState(String(franja.dia));
  const [desde, setDesde] = useState(franja.desde);
  const [hasta, setHasta] = useState(franja.hasta);
  const [errores, setErrores] = useState(erroresDelServidor);
  const [preguntando, setPreguntando] = useState(false);
  const [formulario, enfocarError] = useFocoEnError<HTMLFormElement>();

  const hayCambios = dia !== String(franja.dia) || desde !== franja.desde || hasta !== franja.hasta;

  useEffect(() => alCambiar(hayCambios), [hayCambios, alCambiar]);
  useEffect(() => () => alCambiar(false), [alCambiar]);
  // Al abrir por un rechazo del servidor, el foco va al campo marcado.
  useEffect(() => {
    if (Object.keys(erroresDelServidor).length > 0) enfocarError();
    // Solo al abrir.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function cerrar() {
    if (hayCambios) setPreguntando(true);
    else alCerrar();
  }

  function enviar(e: FormEvent) {
    e.preventDefault();
    const campos: Record<string, string> = {};
    if (desde === "") campos["start_time"] = "Ingresá la hora de inicio";
    if (hasta === "") campos["end_time"] = "Ingresá la hora de fin";
    if (desde !== "" && hasta !== "" && hasta <= desde) campos["end_time"] = "La hora de fin tiene que ser después del inicio.";
    if (Object.keys(campos).length > 0) {
      setErrores(campos);
      enfocarError();
      return;
    }
    alListo({ ...franja, dia: Number(dia), desde, hasta });
  }

  return (
    <>
      <Hoja titulo={nueva ? "Otro horario" : (DIAS[franja.dia] ?? "")} alCerrar={cerrar}>
        <form ref={formulario} className="ajustes disp-hoja" aria-label={nueva ? "Nuevo horario" : "Editar horario"} onSubmit={enviar} noValidate>
          <Campo etiqueta="Desde" error={errores["start_time"]} type="time" value={desde} onChange={(e) => setDesde(e.target.value)} />
          <Campo etiqueta="Hasta" error={errores["end_time"]} type="time" value={hasta} onChange={(e) => setHasta(e.target.value)} />
          <Select etiqueta="Día" error={errores["day_of_week"]} value={dia} onChange={(e) => setDia(e.target.value)}>
            {ORDEN_SEMANA.map((d) => (
              <option key={d} value={d}>
                {DIAS[d]}
              </option>
            ))}
          </Select>
          <button type="submit" className="ajustes-guardar">
            Listo
          </button>
          {!nueva && (
            <button type="button" className="ajustes-enlace" onClick={alQuitar}>
              Quitar
            </button>
          )}
        </form>
      </Hoja>
      {preguntando && <HojaDePregunta seguir={() => setPreguntando(false)} salir={alCerrar} />}
    </>
  );
}
