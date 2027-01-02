import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

// Defensas contra XSS y navegación hacia destinos armados con datos (ARCHITECTURE.md §3.8). Los casos que tienen que fallar y los que
// tienen que pasar están en src/seguridadXss.test.ts: una vía nueva se agrega allá primero.
const DESTINO_INTERNO = ":not(TemplateLiteral[quasis.0.value.raw=/^\\x2f/]):not(Literal[value=/^\\x2f/])";
// Excepciones declaradas del destino de react-router: la ruta de una sección del menú, el destino del paso de MFA, un helper de rutas
// del propio sitio y "destino de MFA o una ruta interna".
const DESTINO_DECLARADO =
  ":not(MemberExpression[object.name='s'][property.name='ruta']):not(Identifier[name='destinoMfa']):not(CallExpression[callee.name='rutaDe']):not(LogicalExpression[left.name='destinoMfa'][right.value=/^\\x2f/])";
const COMPONENTES_DE_RUTA = "JSXOpeningElement[name.name=/^(Link|NavLink|Navigate)$/]";
const ES_HREF = "/^href$/i";

const SINTAXIS_DE_HTML = [
  { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "No se inserta HTML crudo: renderizá el dato como texto." },
  { selector: "MemberExpression[property.name=/^(innerHTML|outerHTML|insertAdjacentHTML)$/]", message: "No se inserta HTML crudo: renderizá el dato como texto." },
  { selector: "MemberExpression[property.value=/^(innerHTML|outerHTML|insertAdjacentHTML)$/]", message: "No se inserta HTML crudo: renderizá el dato como texto." },
  { selector: "MemberExpression[object.name='document'][property.name=/^(write|writeln)$/]", message: "document.write inserta HTML crudo." },
  { selector: "MemberExpression[object.name='document'][property.value=/^(write|writeln)$/]", message: "document.write inserta HTML crudo." },
];

const SINTAXIS_DE_ENLACES = [
  {
    selector: "JSXAttribute[name.name='href'] > JSXExpressionContainer > :not(TemplateLiteral[quasis.0.value.raw='mailto:'])",
    message: "Un href armado con un dato solo puede ser un mailto: con una constante; para ir a otra ruta usá <Link to>.",
  },
  {
    selector: "JSXAttribute[name.name='href'] > JSXExpressionContainer > TemplateLiteral[quasis.0.value.raw='mailto:'] > .expressions:not(Identifier[name=/^[A-Z_]+$/])",
    message: "El mailto: solo admite una constante del propio sitio.",
  },
  {
    selector: `${COMPONENTES_DE_RUTA} > JSXAttribute[name.name='to'] > JSXExpressionContainer > ${DESTINO_INTERNO}${DESTINO_DECLARADO}`,
    message: "El destino de <Link>, <NavLink> y <Navigate> es un literal o una plantilla que empieza con '/', o una de las excepciones declaradas en eslint.config.js (s.ruta, destinoMfa, rutaDe).",
  },
  {
    selector: `${COMPONENTES_DE_RUTA} > JSXAttribute[name.name='to'] > Literal:not([value=/^\\x2f/])`,
    message: "El destino de <Link>, <NavLink> y <Navigate> tiene que empezar con '/'.",
  },
  {
    selector: `CallExpression[callee.name='navigate'] > .arguments:first-child:not(UnaryExpression)${DESTINO_INTERNO}${DESTINO_DECLARADO}`,
    message: "navigate() recibe un literal o una plantilla que empieza con '/', una de las excepciones declaradas en eslint.config.js, o un número negativo.",
  },
  {
    selector: "JSXOpeningElement[name.name=/^(a|area|form|Link|NavLink|Navigate)$/] > JSXSpreadAttribute",
    message: "Un spread de props puede traer href, to o action armados con datos: pasá los atributos de a uno.",
  },
  {
    selector: "JSXAttribute[name.name=/^(action|formAction|xlinkHref)$/] > JSXExpressionContainer",
    message: "action, formAction y xlinkHref no se arman con datos.",
  },
  {
    selector: `Property:matches([key.name=${ES_HREF}], [key.value=${ES_HREF}])`,
    message: "Un objeto con href arma un enlace con datos (spread JSX, createElement): el destino no se arma por código.",
  },
  {
    selector: "CallExpression:matches([callee.name=/^(createElement|cloneElement|jsx|jsxs)$/], [callee.property.name=/^(createElement|cloneElement)$/]) Property:matches([key.name=/^(to|action|formAction)$/], [key.value=/^(to|action|formAction)$/])",
    message: "createElement y cloneElement no arman el destino de un enlace o formulario con datos.",
  },
  {
    selector: `AssignmentExpression[left.type='MemberExpression']:matches([left.property.name=${ES_HREF}], [left.property.value=${ES_HREF}])`,
    message: "No se asigna .href por código (tampoco con ['href']): el destino de un enlace no se arma con datos.",
  },
  {
    selector: "MemberExpression:matches([property.name=/^setAttribute(NS|Node)?$/], [property.value=/^setAttribute(NS|Node)?$/])",
    message: "No se usa setAttribute: el destino de un enlace no se arma con datos.",
  },
];

// Salida del SPA: solo desde un módulo aislado que valida https (ver el override al final), nunca con location ni open.
const SINTAXIS_DE_NAVEGACION = [
  {
    selector: "AssignmentExpression:matches([left.name='location'], [left.property.name='location'], [left.property.value='location'])",
    message: "No se asigna location por código: la navegación hacia afuera no se arma con datos.",
  },
  {
    selector: "MemberExpression:matches([property.name='open'], [property.value='open'])",
    message: "No se usa open (window.open, self.open, globalThis.open...): la navegación hacia afuera no se arma con datos.",
  },
  {
    selector:
      "MemberExpression:matches([property.name=/^(assign|replace)$/], [property.value=/^(assign|replace)$/]):matches([object.name='location'], [object.property.name='location'], [object.property.value='location'])",
    message: "No se usa location.assign ni location.replace: la navegación hacia afuera no se arma con datos.",
  },
  {
    selector: "VariableDeclarator[id.type='ObjectPattern'][init.name=/^(window|self|globalThis|top|parent)$/]",
    message: "No se desestructura window: ni open ni location se sacan del objeto global.",
  },
];

const GLOBALES_DE_NAVEGACION = ["open", "location", "self", "top", "parent"].map((name) => ({
  name,
  message: `No se usa ${name} como global: la navegación hacia afuera no se arma con datos.`,
}));

export default tseslint.config(
  { ignores: ["dist", "node_modules", "src/api/generado"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: globals.browser },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // El navegador nunca habla con Supabase: todo pasa por dashboard-backend (ARCHITECTURE.md §3.1.5).
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: ["@supabase/*", "supabase", "supabase-js"],
              message: "El frontend no usa el SDK de Supabase: hablá con dashboard-backend desde src/api.",
            },
          ],
        },
      ],
      // Los tokens viajan solo en cookies HttpOnly; nada de sesión en el almacenamiento del navegador.
      "no-restricted-globals": [
        "error",
        ...GLOBALES_DE_NAVEGACION,
        { name: "localStorage", message: "No se guarda la sesión en localStorage (ver README)." },
      ],
      // Sin HTML crudo ni texto evaluado (XSS, ARCHITECTURE.md §3.8): React escapa lo que se renderiza y eso no se rodea.
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-script-url": "error",
      "no-restricted-syntax": ["error", ...SINTAXIS_DE_HTML, ...SINTAXIS_DE_ENLACES, ...SINTAXIS_DE_NAVEGACION],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "localStorage", message: "No se guarda la sesión en localStorage (ver README)." },
      ],
    },
  },
  {
    // Preferencias de presentación en el navegador, nunca la sesión ni datos del negocio.
    files: ["src/paginas/turnos/preferenciasLocales.ts"],
    rules: { "no-restricted-globals": ["error", ...GLOBALES_DE_NAVEGACION], "no-restricted-properties": "off" },
  },
  {
    // Único módulo que navega hacia afuera: exige https antes de llamar a location.assign.
    files: ["src/compartido/navegacion.ts"],
    rules: { "no-restricted-syntax": ["error", ...SINTAXIS_DE_HTML, ...SINTAXIS_DE_ENLACES] },
  },
  {
    // Única excepción: la invitación que falta aceptar (un id que solo sirve a la cuenta invitada, nunca la sesión)
    // tiene que sobrevivir a la pestaña nueva que abre el email de recuperación de contraseña.
    files: ["src/auth/invitacionPendiente.ts"],
    rules: { "no-restricted-properties": "off" },
  },
  {
    // La marca al azar del aviso entre pestañas: no es un dato de la sesión ni de la cuenta.
    files: ["src/api/avisoDeSesion.ts"],
    rules: { "no-restricted-properties": "off" },
  },
  {
    files: ["**/*.test.{ts,tsx}", "vite.config.ts", "scripts/**/*.mjs"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    rules: {
      "no-restricted-globals": "off",
      "no-restricted-syntax": "off",
      // Los tests mandan un javascript: del servidor para comprobar que el código lo rechaza.
      "no-script-url": "off",
      // vi.waitFor usa el timeout de Vitest (1 s) y no el asyncUtilTimeout de test/setup.ts: bajo carga vence sin que haya un bug.
      "no-restricted-properties": [
        "error",
        { object: "vi", property: "waitFor", message: "Usá waitFor de @testing-library/react: respeta asyncUtilTimeout de test/setup.ts." },
      ],
    },
  },
);
