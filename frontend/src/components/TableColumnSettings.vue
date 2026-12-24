<template>
  <el-popover placement="bottom-end" :width="340" trigger="click" popper-class="table-column-popper">
    <template #reference>
      <el-button size="small" class="table-column-settings-button" aria-label="表格列设置">
        <el-icon><Setting /></el-icon>
        <span>列设置</span>
      </el-button>
    </template>

    <div class="column-designer">
      <div class="column-designer-head">
        <div>
          <h4>表格列设置</h4>
          <p>拖动排序、拖拽表头或滑块调整列宽，也可控制显隐与对齐。</p>
        </div>
        <el-button text size="small" @click="emit('reset')">恢复</el-button>
      </div>

      <div class="column-list">
        <div
          v-for="(column, index) in columns"
          :key="column.key"
          class="column-item"
          :class="{ 'is-dragging': draggingKey === column.key }"
          draggable="true"
          @dragstart="handleDragStart(column.key, $event)"
          @dragover.prevent="handleDragOver(column.key)"
          @dragend="draggingKey = null"
        >
          <div class="column-main">
            <el-icon class="drag-handle"><Rank /></el-icon>
            <span class="column-label">{{ column.label }}</span>
            <el-switch v-model="column.visible" size="small" :aria-label="`显示${column.label}`" />
          </div>

          <div class="column-width">
            <span>列宽</span>
            <el-slider
              v-model="column.width"
              :min="56"
              :max="460"
              :step="4"
              :disabled="!column.visible"
            />
            <b>{{ column.width }}</b>
          </div>

          <div v-if="showAlign" class="column-align">
            <span>对齐</span>
            <el-radio-group v-model="column.align" size="small" :disabled="!column.visible">
              <el-radio-button value="left">左</el-radio-button>
              <el-radio-button value="center">中</el-radio-button>
              <el-radio-button value="right">右</el-radio-button>
            </el-radio-group>
          </div>

          <div class="column-order-actions">
            <el-button text size="small" :disabled="index === 0" aria-label="上移列" @click="move(index, -1)">
              <el-icon><ArrowUp /></el-icon>
            </el-button>
            <el-button
              text
              size="small"
              :disabled="index === columns.length - 1"
              aria-label="下移列"
              @click="move(index, 1)"
            >
              <el-icon><ArrowDown /></el-icon>
            </el-button>
          </div>
        </div>
      </div>

      <div v-if="actionWidth !== undefined" class="action-width-setting">
        <div class="action-width-head">
          <span>固定操作列宽度</span>
          <b>{{ actionWidth }}px</b>
        </div>
        <el-slider v-model="actionWidth" :min="88" :max="460" :step="4" />
        <p>操作列固定在右侧，不支持隐藏或排序，避免丢失编辑、审批入口。</p>
      </div>
    </div>
  </el-popover>
</template>

<script setup lang="ts">
import { ref } from "vue";
import type { TableColumnPreference } from "@/composables/useTableColumnPreferences";

withDefaults(
  defineProps<{
    showAlign?: boolean;
  }>(),
  {
    showAlign: true,
  },
);

const columns = defineModel<TableColumnPreference[]>({ required: true });
const actionWidth = defineModel<number>("actionWidth");
const emit = defineEmits<{ reset: [] }>();
const draggingKey = ref<string | null>(null);

function move(index: number, direction: -1 | 1) {
  const targetIndex = index + direction;
  if (targetIndex < 0 || targetIndex >= columns.value.length) return;
  const next = [...columns.value];
  const [moved] = next.splice(index, 1);
  next.splice(targetIndex, 0, moved);
  columns.value = next;
}

function reorder(sourceKey: string, targetKey: string) {
  if (sourceKey === targetKey) return;
  const fromIndex = columns.value.findIndex((item) => item.key === sourceKey);
  const toIndex = columns.value.findIndex((item) => item.key === targetKey);
  if (fromIndex < 0 || toIndex < 0) return;

  const next = [...columns.value];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  columns.value = next;
}

function handleDragStart(key: string, event: DragEvent) {
  draggingKey.value = key;
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", key);
  }
}

function handleDragOver(targetKey: string) {
  if (!draggingKey.value) return;
  reorder(draggingKey.value, targetKey);
}
</script>

<style scoped>
.column-designer {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.column-designer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.column-designer-head h4 {
  margin: 0 0 4px;
  font-size: 14px;
  color: var(--xc-text);
}

.column-designer-head p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--xc-text-muted);
}

.column-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: min(58vh, 480px);
  overflow-y: auto;
  padding-right: 2px;
}

.column-item {
  padding: 10px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-card-bg);
}

.column-item.is-dragging {
  opacity: 0.55;
  border-color: var(--xc-primary);
}

.column-main {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drag-handle {
  cursor: move;
  color: var(--xc-text-muted);
}

.column-label {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--xc-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.column-width,
.column-align {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.column-width {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) 30px;
}

.column-width b {
  text-align: right;
  color: var(--xc-text-secondary);
  font-variant-numeric: tabular-nums;
}

.column-order-actions {
  display: flex;
  justify-content: flex-end;
  gap: 2px;
  margin-top: 2px;
}

.action-width-setting {
  padding-top: 12px;
  border-top: 1px solid var(--xc-border);
}

.action-width-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.action-width-head b {
  color: var(--xc-text);
  font-variant-numeric: tabular-nums;
}

.action-width-setting p {
  margin: -4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--xc-text-muted);
}

.table-column-settings-button {
  font-weight: 500;
}
</style>
