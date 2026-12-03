<template>
  <el-dropdown trigger="click" placement="bottom-end" @command="onSelect">
    <button class="theme-toggle" type="button" :title="buttonLabel" :aria-label="buttonLabel">
      <el-icon :size="17" aria-hidden="true">
        <Moon v-if="appStore.isDark" />
        <Sunny v-else />
      </el-icon>
    </button>
    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item
          v-for="option in options"
          :key="option.value"
          :command="option.value"
          :class="{ 'is-active-theme': appStore.themeMode === option.value }"
        >
          <span class="theme-option">
            <span class="theme-option-left">
              <el-icon :size="15" aria-hidden="true"><component :is="option.icon" /></el-icon>
              <span>{{ option.label }}</span>
            </span>
            <el-icon v-if="appStore.themeMode === option.value" :size="14" aria-hidden="true">
              <Check />
            </el-icon>
          </span>
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Check, Monitor, Moon, Sunny } from "@element-plus/icons-vue";
import { useAppStore, type ThemeMode } from "@/stores/app";

const appStore = useAppStore();

const options: Array<{ value: ThemeMode; label: string; icon: typeof Sunny }> = [
  { value: "light", label: "浅色模式", icon: Sunny },
  { value: "dark", label: "暗黑模式", icon: Moon },
  { value: "system", label: "跟随系统", icon: Monitor },
];

const buttonLabel = computed(() => {
  const current = options.find((o) => o.value === appStore.themeMode)?.label ?? "跟随系统";
  return `切换主题（当前：${current}）`;
});

function onSelect(command: ThemeMode) {
  appStore.setThemeMode(command);
}
</script>

<style scoped>
.theme-toggle {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-control-bg);
  color: var(--xc-text);
  font: inherit;
  cursor: pointer;
  transition: background-color 0.16s ease, border-color 0.16s ease;
}

.theme-toggle:hover {
  background: var(--xc-surface-muted);
}

.theme-toggle:focus-visible {
  outline: 2px solid var(--xc-primary);
  outline-offset: 2px;
}

.theme-option {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-width: 112px;
}

.theme-option-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

:global(.el-dropdown-menu__item.is-active-theme) {
  color: var(--xc-primary);
  font-weight: 600;
}
</style>
