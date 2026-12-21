import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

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
        { name: "localStorage", message: "No se guarda la sesión en localStorage (ver README)." },
      ],
      // Sin HTML crudo ni texto evaluado (XSS, ARCHITECTURE.md §6.1): React escapa lo que se renderiza y eso no se rodea.
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-script-url": "error",
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "No se inserta HTML crudo: renderizá el dato como texto." },
        { selector: "MemberExpression[property.name=/^(innerHTML|outerHTML|insertAdjacentHTML)$/]", message: "No se inserta HTML crudo: renderizá el dato como texto." },
        { selector: "MemberExpression[object.name='document'][property.name=/^(write|writeln)$/]", message: "document.write inserta HTML crudo." },
        {
          selector: "AssignmentExpression[left.type='MemberExpression'][left.property.name='href']",
          message: "No se asigna .href por código: el destino de un enlace no se arma con datos.",
        },
        {
          selector: "CallExpression[callee.property.name='setAttribute'][arguments.0.value=/^href$/i]",
          message: "No se asigna href con setAttribute: el destino de un enlace no se arma con datos.",
        },
        {
          selector: "AssignmentExpression[left.name='location'], AssignmentExpression[left.type='MemberExpression'][left.property.name='location']",
          message: "No se asigna location por código: la navegación hacia afuera no se arma con datos.",
        },
        {
          selector: "JSXAttribute[name.name='href'] > JSXExpressionContainer > :not(TemplateLiteral[quasis.0.value.raw='mailto:'])",
          message: "Un href armado con un dato solo puede ser un mailto: con una constante; un destino externo pasa por irAUrlExterna (compartido/navegacion.ts), que exige https.",
        },
        {
          selector: "JSXAttribute[name.name='href'] > JSXExpressionContainer > TemplateLiteral[quasis.0.value.raw='mailto:'] > .expressions:not(Identifier[name=/^[A-Z_]+$/])",
          message: "El mailto: solo admite una constante del propio sitio.",
        },
      ],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "localStorage", message: "No se guarda la sesión en localStorage (ver README)." },
      ],
    },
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
