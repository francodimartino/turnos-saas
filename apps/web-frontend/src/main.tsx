import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
import { urlApi } from "./api/entorno";
import { iniciarSentry } from "./observabilidad/sentry";
import "./compartido/ui/tokens.css";
import "./compartido/ui/base.css";
import "./compartido/ui/componentes.css";
import "./estilos.css";

iniciarSentry(import.meta.env.VITE_SENTRY_DSN);
// Falla al arrancar, y no recién en el primer pedido, si el origen del backend falta o es inválido.
urlApi();

const raiz = document.getElementById("root");
if (!raiz) throw new Error("Falta el elemento #root");

createRoot(raiz).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
