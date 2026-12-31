import { Route, Routes } from "react-router-dom";
import { Landing } from "./paginas/Landing";
import { NoEncontrada } from "./paginas/NoEncontrada";
import { MisDatos } from "./paginas/MisDatos";
import { MisTurnos } from "./paginas/MisTurnos";
import { PaginaNegocio } from "./paginas/PaginaNegocio";
import { TurnoDelEnlace } from "./paginas/TurnoDelEnlace";
import { HuecoDelEnlace } from "./paginas/HuecoDelEnlace";
import { Privacidad } from "./paginas/Privacidad";

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/privacidad" element={<Privacidad />} />
      <Route path="/:slug" element={<PaginaNegocio />} />
      <Route path="/:slug/mis-turnos" element={<MisTurnos />} />
      <Route path="/:slug/mis-datos" element={<MisDatos />} />
      <Route path="/:slug/turno" element={<TurnoDelEnlace />} />
      <Route path="/:slug/hueco" element={<HuecoDelEnlace />} />
      <Route path="*" element={<NoEncontrada />} />
    </Routes>
  );
}
