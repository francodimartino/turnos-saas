import { NavLink } from "react-router-dom";

interface Props {
  /** La sección a la que lleva: una ruta fija de la app y su nombre. */
  s: { ruta: string; etiqueta: string };
}

/** Enlace de pestaña: el de la pantalla actual lleva `aria-current="page"` y se pinta como píldora de tinta. */
export function Pestana({ s }: Props) {
  return (
    <NavLink to={s.ruta} end={s.ruta === "/"} className="ui-pestana">
      {s.etiqueta}
    </NavLink>
  );
}
