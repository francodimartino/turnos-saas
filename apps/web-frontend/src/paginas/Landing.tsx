import { Marco } from "../compartido/Marco";
import { Troquel } from "../compartido/talon/Troquel";
import { EMAIL_CONTACTO } from "../contacto";
import "./landing.css";

const PASOS = [
  { titulo: "Armás tu negocio", texto: "Servicios, profesionales y horarios." },
  { titulo: "Compartís tu link", texto: "agendemos.ar/tu-negocio" },
  { titulo: "Tus clientes reservan", texto: "Sin crear cuenta ni contraseña." },
];

/** Página de inicio para negocios: propuesta, contacto y los tres pasos, cada uno como un talón. No llama a la API. */
export function Landing() {
  return (
    <Marco sitio clase="inicio">
      <section aria-labelledby="propuesta">
        <h1 id="propuesta">
          Turnos online <em className="voz">para tu negocio.</em>
        </h1>
        <p className="inicio-texto">
          Tus clientes van a poder reservar, cambiar y cancelar solos, desde el celular. Vos te dedicás a atender. Estamos
          preparando el servicio: todavía no está abierto.
        </p>
        <a href={`mailto:${EMAIL_CONTACTO}`} className="ui-boton ui-boton-cliente inicio-boton">
          Sumar mi negocio
        </a>
        <p className="inicio-correo">
          <a href={`mailto:${EMAIL_CONTACTO}`} className="ui-enlace-suelto">
            {EMAIL_CONTACTO}
          </a>
        </p>
      </section>

      <section aria-labelledby="como-funciona">
        <h2 id="como-funciona" className="ui-solo-lectores">
          Cómo funciona
        </h2>
        {/* `role="list"`: sin viñetas, Safari deja de anunciarla como lista. */}
        <ol className="inicio-talones" role="list">
          {PASOS.map((paso, i) => (
            <li key={paso.titulo}>
              <div className="inicio-paso">
                <p className="inicio-numero" aria-hidden="true">
                  {i + 1}
                </p>
                <h3>{paso.titulo}</h3>
              </div>
              <Troquel>
                <p>{paso.texto}</p>
              </Troquel>
            </li>
          ))}
        </ol>
      </section>
    </Marco>
  );
}
