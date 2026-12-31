import { createApp } from "vue";
import { createPinia } from "pinia";
import ElementPlus from "element-plus";
import zhCn from "element-plus/es/locale/lang/zh-cn";
import "element-plus/dist/index.css";
import "element-plus/theme-chalk/dark/css-vars.css";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Box,
  ChatDotRound,
  Check,
  Close,
  Coin,
  CopyDocument,
  DataAnalysis,
  Delete,
  Document,
  DocumentChecked,
  Download,
  Edit,
  Expand,
  Filter,
  Fold,
  Goods,
  Lock,
  Menu,
  Monitor,
  Moon,
  MoreFilled,
  OfficeBuilding,
  Paperclip,
  Plus,
  Present,
  Printer,
  Rank,
  Refresh,
  RefreshLeft,
  Search,
  Setting,
  ShoppingCart,
  Sunny,
  Tickets,
  Upload,
  User,
  UserFilled,
  Van,
  View,
  Wallet,
  Warning,
} from "@element-plus/icons-vue";

import App from "./App.vue";
import router from "./router";
import { permDirective } from "./directives/perm";
import { useAppStore } from "./stores/app";
import { useAuthStore } from "./stores/auth";
import { registerUnauthorizedHandler } from "./utils/request";
import "./styles/main.css";

const USED_ICONS = {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Box,
  ChatDotRound,
  Check,
  Close,
  Coin,
  CopyDocument,
  DataAnalysis,
  Delete,
  Document,
  DocumentChecked,
  Download,
  Edit,
  Expand,
  Filter,
  Fold,
  Goods,
  Lock,
  Menu,
  Monitor,
  Moon,
  MoreFilled,
  OfficeBuilding,
  Paperclip,
  Plus,
  Present,
  Printer,
  Rank,
  Refresh,
  RefreshLeft,
  Search,
  Setting,
  ShoppingCart,
  Sunny,
  Tickets,
  Upload,
  User,
  UserFilled,
  Van,
  View,
  Wallet,
  Warning,
};

const app = createApp(App);

for (const [key, component] of Object.entries(USED_ICONS)) {
  app.component(key, component);
}

const pinia = createPinia();
app.use(pinia);
const appStore = useAppStore(pinia);
const authStore = useAuthStore(pinia);

registerUnauthorizedHandler(() => {
  authStore.clearSession();
  appStore.reset();
  const current = router.currentRoute.value;
  if (current.name !== "Login") {
    router.replace({ name: "Login", query: { redirect: current.fullPath } }).catch(() => {});
  }
});

app.use(router);
app.use(ElementPlus, { locale: zhCn });
app.directive("perm", permDirective);

app.mount("#app");
