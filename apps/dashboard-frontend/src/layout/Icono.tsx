/** Trazos de los íconos de la navegación, por ruta de la sección. Son decorativos: el nombre lo da el texto. */
const TRAZOS: Record<string, string> = {
  "/": "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  "/turnos": "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  "/clientes": "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 11a3 3 0 1 0 0-6M22 20c0-3-2-5-5-5",
  "/cancelar-por-email": "M3 6h18v12H3zM3 7l9 6 9-6",
  "/servicios":
    "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8.5 7.5L20 19M8.5 16.5L20 5",
  "/profesionales": "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 4-6 8-6s8 2 8 6",
  "/disponibilidad": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  "/local": "M4 10h16v10H4zM3 10l2-6h14l2 6M10 20v-5h4v5",
  "/apariencia": "M12 21a9 9 0 1 1 9-9c0 2-2 3-4 3h-2a2 2 0 0 0-1 4c0 1-1 2-2 2zM7.5 11h.01M10 7h.01M15 7h.01",
  "/avisos": "M6 16V11a6 6 0 1 1 12 0v5l2 2H4zM10 21h4",
  "/equipo": "M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM16 11a3 3 0 1 0 0-6M2 20c0-3 3-5 6-5s6 2 6 5M16 15c3 0 6 2 6 5",
  "/cuenta": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6.5 18c1-2 3-3 5.5-3s4.5 1 5.5 3",
  mas: "M5 12h.01M12 12h.01M19 12h.01",
};

const PUNTO = "M12 12h.01";

export function Icono({ nombre }: { nombre: string }) {
  return (
    <svg
      className="marco-icono"
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={TRAZOS[nombre] ?? PUNTO} />
    </svg>
  );
}
