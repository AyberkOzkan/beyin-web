// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["beyin_web/static/vendor/**"] },
  {
    ...js.configs.recommended,
    files: ["beyin_web/static/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: globals.browser,
    },
  },
  {
    files: ["beyin_web/static/sw.js"],
    languageOptions: { globals: globals.serviceworker },
  },
];
