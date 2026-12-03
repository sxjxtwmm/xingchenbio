import { createApp } from "vue";
import { createPinia } from "pinia";
import ElementPlus from "element-plus";
import zhCn from "element-plus/es/locale/lang/zh-cn";
import "element-plus/dist/index.css";
import "element-plus/theme-chalk/dark/css-vars.css";
import * as ElementPlusIconsVue from "@element-plus/icons-vue";

import App from "./App.vue";
import router from "./router";
import { permDirective } from "./directives/perm";
import { useAppStore } from "./stores/app";
import "./styles/main.css";

const app = createApp(App);

for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component);
}

const pinia = createPinia();
app.use(pinia);
useAppStore(pinia);
app.use(router);
app.use(ElementPlus, { locale: zhCn });
app.directive("perm", permDirective);

app.mount("#app");
