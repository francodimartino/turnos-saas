import { useId, useRef, useState, type KeyboardEvent } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { Icono } from "./Icono";
import type { Grupo, Seccion } from "./permisos";

const TITULOS: Record<Exclude<Grupo, "cuenta">, string> = { dia: "Día a día", catalogo: "Catálogo", local: "Local" };

interface Props {
  /** Ya filtradas por permisos. */
  secciones: readonly Seccion[];
  alSalir: () => void;
}

/**
 * Una sola navegación para los dos tamaños (así cada enlace existe una vez): barra lateral en la computadora y
 * barra inferior en el celular, donde lo que no entra se despliega con "Más".
 */
export function Navegacion({ secciones, alSalir }: Props) {
  const { pathname } = useLocation();
  // Ruta en la que se abrió "Más": al cambiar de pantalla queda cerrado solo.
  const [abiertoEn, setAbiertoEn] = useState<string | null>(null);
  const abierto = abiertoEn === pathname;
  const boton = useRef<HTMLButtonElement>(null);
  const id = useId();

  const enBarra = secciones.filter((s) => s.enBarra);
  const resto = secciones.filter((s) => !s.enBarra);
  const delGrupo = (lista: readonly Seccion[], grupo: Grupo | undefined) => lista.filter((s) => s.grupo === grupo);
  const actualEnMas = resto.some((s) => (s.ruta === "/" ? pathname === "/" : pathname.startsWith(s.ruta)));
  const idTitulo = (grupo: Grupo) => `${id}-${grupo}`;
  const cerrar = () => setAbiertoEn(null);

  function alPulsar(e: KeyboardEvent) {
    if (e.key !== "Escape" || !abierto) return;
    cerrar();
    boton.current?.focus();
  }

  function lista(items: readonly Seccion[], clase: string, grupo?: Grupo) {
    if (items.length === 0) return null;
    return (
      <ul className={clase} aria-labelledby={grupo && grupo !== "cuenta" ? idTitulo(grupo) : undefined}>
        {items.map((s) => (
          <li key={s.ruta}>
            <NavLink className="marco-enlace" to={s.ruta} end={s.ruta === "/"} onClick={cerrar}>
              <Icono nombre={s.ruta} />
              <span>{s.etiqueta}</span>
            </NavLink>
          </li>
        ))}
      </ul>
    );
  }

  function titulo(grupo: Exclude<Grupo, "cuenta">) {
    if (delGrupo(secciones, grupo).length === 0) return null;
    return (
      <p className="marco-grupo" id={idTitulo(grupo)}>
        {TITULOS[grupo]}
      </p>
    );
  }

  return (
    <>
      {abierto && <div className="marco-velo" aria-hidden="true" onClick={cerrar} />}
      <nav
        className="marco-nav"
        aria-label="Secciones"
        onKeyDown={alPulsar}
        // Si el foco sale de la navegación, "Más" no queda abierto tapando lo que se está recorriendo.
        onBlur={(e) => e.relatedTarget && !e.currentTarget.contains(e.relatedTarget) && cerrar()}
      >
        {titulo("dia")}
        {lista(enBarra, "marco-lista marco-barra", "dia")}
        <button
          ref={boton}
          type="button"
          className="marco-mas"
          aria-expanded={abierto}
          aria-controls={id}
          data-actual={actualEnMas}
          onClick={() => setAbiertoEn(abierto ? null : pathname)}
        >
          <Icono nombre="mas" />
          <span>Más</span>
        </button>
        <div id={id} className="marco-resto" data-abierto={abierto}>
          {lista(delGrupo(resto, "dia"), "marco-lista", "dia")}
          {lista(delGrupo(resto, undefined), "marco-lista")}
          {titulo("catalogo")}
          {lista(delGrupo(resto, "catalogo"), "marco-lista", "catalogo")}
          {titulo("local")}
          {lista(delGrupo(resto, "local"), "marco-lista", "local")}
          <div className="marco-pie">
            {lista(delGrupo(resto, "cuenta"), "marco-lista")}
            <button type="button" className="marco-salir" onClick={alSalir}>
              Cerrar sesión
            </button>
          </div>
        </div>
      </nav>
    </>
  );
}
