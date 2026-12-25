import process from "node:process";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  server: {
    proxy: {
      "^/(api/v1|auth|users|contacts|chats|media|admin|emojis|ws)(/|[?]|$)": {
        target: process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000",
        ws: true,
      },
    },
  },
});
