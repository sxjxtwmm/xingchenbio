import { fileURLToPath, URL } from "node:url";
import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const apiTarget = env.VITE_API_PROXY_TARGET || "http://127.0.0.1:5000";

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
    },
    build: {
      chunkSizeWarningLimit: 600,
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (!id.includes("node_modules")) return undefined;
            if (id.includes("@element-plus/icons-vue")) return "vendor-el-icons";
            if (id.includes("element-plus")) return "vendor-element-plus";
            if (id.includes("vue-router") || id.includes("pinia") || id.includes("/vue/")) {
              return "vendor-vue";
            }
            if (id.includes("axios")) return "vendor-http";
            return "vendor-misc";
          },
        },
      },
    },
    server: {
      host: env.VITE_DEV_HOST || "0.0.0.0",
      port: 5173,
      allowedHosts: true, // 放开所有 Host 访问（Vite 5.4+ 写法为 true）
      proxy: {
        "/api": {
          target: apiTarget,
          changeOrigin: true,
        },
      },
    },
  };
});
