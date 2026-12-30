import { Marco } from "../compartido/Marco";
import { Tarjeta } from "../compartido/ui/Tarjeta";
import { EMAIL_CONTACTO } from "../contacto";
import { PLAZOS, PROVEEDORES, VERSION_POLITICA } from "../politica";
import "./privacidad.css";

/** Política de privacidad de Agendemos: qué datos se piden, para qué, con quién se comparten, por cuánto tiempo y qué derechos hay. */
export function Privacidad() {
  return (
    <Marco sitio>
      <div className="politica">
        <header className="politica-encabezado">
          <h1>Política de privacidad</h1>
          <p>
            Versión de la política: <span data-testid="version-politica">{VERSION_POLITICA}</span>
          </p>
        </header>
        <Tarjeta className="politica-hoja">
          <p>
            Agendemos es el servicio que usa cada negocio para recibir reservas de turnos. Esta política explica qué datos
            tuyos tratamos cuando reservás un turno, para qué, con quién los compartimos, cuánto tiempo los guardamos y cómo
            ejercer tus derechos según la Ley 25.326 de Protección de los Datos Personales.
          </p>

          <h2>Qué datos pedimos y recolectamos</h2>
          <ul>
            <li>
              <strong>Email:</strong> lo pedimos para enviarte un código de acceso y confirmar que sos vos. Es lo que
              identifica tu ficha en el negocio.
            </li>
            <li>
              <strong>Nombre y teléfono:</strong> los pedimos al reservar, para que el negocio sepa quién viene y pueda
              contactarte. El teléfono no está verificado y no lo usamos para reconocerte.
            </li>
            <li>
              <strong>Tus turnos:</strong> el servicio, el profesional, el día y la hora, y si se cancelaron o se movieron.
            </li>
            <li>
              <strong>Tu aceptación de esta política:</strong> guardamos qué versión aceptaste y cuándo.
            </li>
            <li>
              <strong>Sesión:</strong> al ingresar con el código guardamos una sesión en tu dispositivo, mediante una cookie
              necesaria para el funcionamiento. En nuestra base solo queda una huella (hash) de su valor, nunca el valor.
            </li>
            <li>
              <strong>Código de acceso:</strong> guardamos solo una huella del código y del email, no el código ni el email
              tal cual, junto con una huella de tu dirección IP.
            </li>
            <li>
              <strong>Dirección IP:</strong> la usamos para limitar abusos (cuántos códigos se piden y cuántos intentos
              fallidos se hacen por hora). No la guardamos en claro: solo queda una huella que no permite recuperar la IP.
            </li>
            <li>
              <strong>Reportes de un negocio:</strong> si usás &quot;Reportar este negocio&quot;, el motivo que elegiste y el
              detalle que escribas se envían por email al equipo de Agendemos y no se guardan en nuestra base de datos. No
              te pedimos ni enviamos ningún dato tuyo, y el email no incluye tu dirección IP. En la base solo queda una
              huella de tu IP, que usamos para limitar abusos y se elimina sola en una hora. No incluyas datos personales en
              el detalle.
            </li>
            <li>
              <strong>Registro de acciones:</strong> dejamos constancia de las acciones importantes (reservar, cancelar,
              aceptar la política, pedir el borrado) sin guardar en ella tus datos personales.
            </li>
          </ul>

          <h2>Para qué los usamos</h2>
          <ul>
            <li>Identificarte y permitirte reservar, ver, cancelar y mover tus turnos.</li>
            <li>Avisarte sobre tus turnos por email y, si usás el bot del negocio, por Telegram.</li>
            <li>Que el negocio gestione su agenda y sus clientes.</li>
            <li>Proteger el servicio contra abusos y fraudes.</li>
          </ul>
          <p>No vendemos tus datos ni los usamos para publicidad.</p>

          <h2>Quién más los trata</h2>
          <p>Para prestar el servicio usamos estos proveedores, que pueden tratar tus datos en otros países:</p>
          <ul>
            {PROVEEDORES.map((p) => (
              <li key={p.nombre}>
                <strong>{p.nombre}:</strong> {p.para}.
              </li>
            ))}
          </ul>
          <p>
            El negocio con el que reservás también ve tus datos y tus turnos, porque es quien te atiende y responsable de su
            base de clientes.
          </p>

          <h2>Cuánto tiempo los guardamos</h2>
          <ul>
            <li>
              <strong>Códigos de acceso:</strong> valen {PLAZOS.codigoVigenciaMinutos} minutos y se conservan hasta{" "}
              {PLAZOS.topesConservacionMinutos} minutos desde que se piden, para poder aplicar los límites por hora.
            </li>
            <li>
              <strong>Registros anti-abuso</strong> (pedidos de códigos, intentos fallidos y reservas por IP): hasta{" "}
              {PLAZOS.topesConservacionMinutos} minutos.
            </li>
            <li>
              <strong>Sesión:</strong> dura hasta {PLAZOS.sesionDias} días en tu dispositivo y vence antes si pasan{" "}
              {PLAZOS.sesionInactividadDias} días sin usarla, si cerrás sesión o si pedís el borrado.
            </li>
            <li>
              <strong>Tu ficha y tus turnos:</strong> mientras el negocio siga usando Agendemos o hasta que pidas el borrado.
              Si el negocio se da de baja, sus datos se eliminan después de un período de gracia.
            </li>
            <li>
              <strong>Al borrar tus datos:</strong> anonimizamos tu ficha (nombre, teléfono y email) y eliminamos tus canales,
              sesiones y códigos. Los turnos pasados quedan sin vínculo con vos, para que el negocio conserve sus números, y
              tus turnos futuros pendientes se cancelan.
            </li>
          </ul>

          <h2>Tus derechos</h2>
          <p>
            Tenés derecho a acceder a tus datos, rectificarlos, actualizarlos y suprimirlos, según la Ley 25.326. Podés
            ejercerlos así:
          </p>
          <ul>
            <li>
              <strong>Acceso y supresión:</strong> desde la sección &quot;Mis datos&quot; de la página del negocio, con un
              código enviado a tu email hace menos de {PLAZOS.verificacionRecienteMinutos} minutos.
            </li>
            <li>
              <strong>Rectificación:</strong> pedíselo al negocio o escribinos al contacto de abajo.
            </li>
          </ul>
          <p>
            La Agencia de Acceso a la Información Pública, como órgano de control de la Ley 25.326, tiene la atribución de
            atender denuncias y reclamos de quienes consideren afectados sus derechos.
          </p>

          <h2>Contacto</h2>
          <p>
            Para consultas sobre esta política o para ejercer tus derechos, escribinos a{" "}
            <a href={`mailto:${EMAIL_CONTACTO}`}>{EMAIL_CONTACTO}</a>.
          </p>
        </Tarjeta>
      </div>
    </Marco>
  );
}
