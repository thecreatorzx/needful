// Run from the repo root: npm --prefix tools/lint run lint
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["spike/**", "data/**", ".venv/**"] },
  js.configs.recommended,
  {
    files: ["**/*.{js,mjs}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: { ...globals.browser, ...globals.node, ...globals.serviceworker },
    },
  },
  // these names live inside the made-up YouTube player that the check writes for itself
  { files: ["scripts/ui_quiet.mjs"], languageOptions: { globals: { pause: "readonly", orders: "readonly" } } },
];
