import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Turno } from "./api/turnos";
import { HojaDePregunta } from "./compartido/AvisoDeCambios";
import { Entrada } from "./compartido/Entrada";
import { FormularioDeSeccion } from "./compartido/FormularioDeSeccion";
import { ProveedorEnVuelo } from "./compartido/turnos/enVuelo";
import { Hoja } from "./compartido/ui/Hoja";
import { PaginaAvisos } from "./paginas/avisos/PaginaAvisos";
import { FichaCliente } from "./paginas/clientes/FichaCliente";
import { TalonDeTarea } from "./paginas/hoy/TalonDeTarea";
import { DetalleTurno } from "./paginas/turnos/DetalleTurno";
import { GrillaDia } from "./paginas/turnos/GrillaDia";
import { instalarBackend, sesionDe } from "./test/falsoBackend";
import { montarConSesion } from "./test/montar";

/*
 * Cada título con datos cargados usa el ajuste: con una palabra que no entra (jsdom no mide: se simula que todo
 * desborda) queda cortado con guion. Si una pantalla deja de usarlo, su caso falla.
 */
const LARGO = "Maximilianahollingsworthington";

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(100);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(400);
});
afterEach(() => vi.restoreAllMocks());

async function cortado(nombre: string | RegExp) {
  const titulo = await screen.findByRole("heading", { name: nombre });
  await waitFor(() => expect(titulo.style.hyphens).toBe("auto"));
  expect(titulo.style.overflowWrap).toBe("anywhere");
}

const nada = () => undefined;
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });

describe("títulos con datos cargados", () => {
  it("el de una hoja", async () => {
    render(
      <Hoja titulo={LARGO} alCerrar={nada}>
        contenido
      </Hoja>,
    );
    await cortado(LARGO);
  });

  it("el de una pregunta", async () => {
    render(<HojaDePregunta titulo={LARGO} salir={nada} />);
    await cortado(LARGO);
  });

  it("el de un formulario de sección", async () => {
    render(
      <FormularioDeSeccion seccion="Servicios" titulo={LARGO} alVolver={nada}>
        contenido
      </FormularioDeSeccion>,
    );
    await cortado(LARGO);
  });

  it("el de una pantalla de entrada", async () => {
    render(
      <MemoryRouter>
        <Entrada titulo={LARGO}>contenido</Entrada>
      </MemoryRouter>,
    );
    await cortado(LARGO);
  });

  it("el de un talón de Hoy", async () => {
    render(
      <TalonDeTarea
        tarea={{ tipo: "aprobar", cantidad: 1, turnos_nuevos: 1, cambios: 0, vence_at: "2030-03-06T20:00:00-03:00" }}
        textos={{ cifra: "1", titulo: LARGO, detalle: "x", boton: "Revisar" }}
        puedeActuar={false}
        sinConexion={false}
        alActuar={nada}
      />,
    );
    await cortado(LARGO);
  });

  it("el nombre en el detalle del turno", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER] });
    const turno = {
      id: "t-1",
      customer_name: LARGO,
      sin_cliente_identificable: false,
      status: "completed",
      service_name: "Corte",
      professional_name: "Ana",
      start_at: "2030-03-06T10:00:00-03:00",
      end_at: "2030-03-06T10:30:00-03:00",
      starts_at_propuesto: null,
    } as Turno;
    montarConSesion(
      <ProveedorEnVuelo>
        <DetalleTurno turno={turno} ahora={0} diaVisible="2030-03-06" puedeGestionar={false} alCambiar={nada} recordatorioEnviado={false} alRecordar={nada} alFallarNotas={nada} mensajeAbierto={false} />
      </ProveedorEnVuelo>,
    );
    await cortado(LARGO);
  });

  it("el nombre de cada columna de la Agenda", async () => {
    render(<GrillaDia dia="2030-03-06" columnas={[{ id: "p-1", nombre: LARGO, color: 1, bloques: [], huecos: [] }]} limites={[540, 600]} pxHora={60} ahora={0} elegido={null} alElegir={nada} alElegirHueco={nada} />);
    await cortado(LARGO);
  });

  it("el nombre en la ficha del cliente", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /clientes/c-1": [{ cuerpo: { id: "c-1", name: LARGO, phone: null, email: null, canales: [], extra_data: {}, visitas: 0, sin_cliente_identificable: false, deleted_at: null, notas: null } }],
    });
    montarConSesion(
      <FichaCliente
        id="c-1"
        camposExtra={[]}
        puedeEditar={false}
        puedeAnonimizar={false}
        puedeUnir={false}
        unida={false}
        alCambiar={nada}
        alAbrirHoja={nada}
        alUnir={nada}
        alAnonimizar={nada}
        alCerrar={nada}
        alFallarNotas={nada}
      />,
    );
    await cortado(LARGO);
  });

  it("el de cada persona en Avisos al negocio", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/avisos": [{ cuerpo: { canales: [{ canal: "email", disponible: true }], staff: [{ id: "s-1", nombre: LARGO, email: null, es_yo: false, es_default: true, recibe_avisos: true, canal_email: true }] } }],
    });
    montarConSesion(<PaginaAvisos />);
    await cortado(LARGO);
  });
});
