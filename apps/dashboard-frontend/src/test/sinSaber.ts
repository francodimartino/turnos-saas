import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { expect } from "vitest";

/** No se sabe si se guardó: un solo botón, con el foco, que vuelve a leer y saca la pregunta. */
export async function mirarComoQuedo(u: UserEvent) {
  const hoja = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
  const boton = within(hoja).getByRole("button");
  expect(boton).toHaveTextContent("Ver cómo quedó");
  // La hoja puede estar en pantalla antes de que el efecto que mueve el foco haya corrido.
  await waitFor(() => expect(boton).toHaveFocus());
  expect(screen.queryByText(/No se guardó/)).toBeNull();
  await u.click(boton);
  await waitFor(() => expect(screen.queryByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeNull());
  // El destino del foco puede habilitarse un instante después de que la pregunta se va.
  await waitFor(() => expect(document.body).not.toHaveFocus());
}
