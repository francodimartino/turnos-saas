import { useEffect, useRef } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { completarCallbackCalendar } from "../api/calendar";
import { listarProfesionales } from "../api/catalogo";
import { ErrorApi } from "../api/cliente";
import { useSinSaber } from "../compartido/useSinSaber";
import { esResultadoConocido } from "./calendar/resultados";
import "../compartido/ajustes.css";

/**
 * Vuelta de Google cuando `GOOGLE_OAUTH_REDIRECT_URI` apunta al dashboard: lee `code`, `state` y `error` de la
 * query, se los pasa al backend (que valida el `state` firmado) y vuelve a /profesionales con el resultado.
 * El `code` es de un solo uso: se canjea una única vez aunque el componente se monte dos veces.
 */
export function CalendarCallback() {
  const [consulta] = useSearchParams();
  const navegar = useNavigate();
  const enviado = useRef(false);
  // Quien ya salió de esta pantalla no vuelve a ser llevado a otra cuando contesta el backend.
  const abierta = useRef(true);
  useEffect(() => {
    abierta.current = true;
    return () => {
      abierta.current = false;
    };
  }, []);
  const { preguntar, hoja } = useSinSaber();

  useEffect(() => {
    if (enviado.current) return;
    enviado.current = true;
    const code = consulta.get("code") ?? "";
    const state = consulta.get("state") ?? "";
    const error = consulta.get("error") ?? "";

    function volver(resultado: string, profesional?: string) {
      if (!abierta.current) return;
      const destino = new URLSearchParams({ google_calendar: resultado });
      if (profesional) destino.set("profesional", profesional);
      // `replace`: el `code` no queda en el historial del navegador.
      navegar(`/profesionales?${destino.toString()}`, { replace: true });
    }

    completarCallbackCalendar(code, state, error).then(
      (r) => volver("ok", r.profesional_id),
      (e: unknown) => {
        if (e instanceof ErrorApi && esResultadoConocido(e.codigo)) volver(e.codigo);
        // Pudo haber quedado conectado: se mira en la ficha del profesional.
        else if (!preguntar(e, listarProfesionales, () => navegar("/profesionales", { replace: true }))) volver("error");
      },
    );
  }, [consulta, navegar, preguntar]);

  return (
    <section className="ajustes">
      <h1>Google Calendar</h1>
      {hoja}
      <p role="status" aria-busy="true" className="ajustes-tarjeta">
        Conectando con Google Calendar…
      </p>
    </section>
  );
}
