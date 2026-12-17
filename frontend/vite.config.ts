import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// One file for the dev server, the production build and the tests.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  test: {
    // The tests cover pure functions (no browser needed).
    environment: "node",
  },
});
