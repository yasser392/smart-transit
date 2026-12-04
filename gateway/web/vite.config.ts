import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the UI on :5173 and forwards /api to the running gateway.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": process.env.GATEWAY_URL ?? "http://localhost:8080" } },
  build: { outDir: "dist", sourcemap: false },
});
