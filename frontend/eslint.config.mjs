import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";
export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  { rules: { "@typescript-eslint/no-explicit-any": "error" } },
  globalIgnores([
    ".next/**",
    ".npm-cache/**",
    "coverage/**",
    "test-results/**",
    "playwright-report/**",
    "types/api.generated.ts",
    "next-env.d.ts",
  ]),
]);
