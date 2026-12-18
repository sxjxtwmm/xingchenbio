<template>
  <div class="spec-qty-input">
    <div class="spec-qty-row">
      <el-input-number
        :model-value="quantity"
        :min="0.0001"
        :step="step"
        :precision="4"
        size="small"
        controls-position="right"
        style="width: 96px"
        @update:model-value="onQtyChange"
      />
      <el-select
        :model-value="unit"
        filterable
        allow-create
        default-first-option
        :reserve-keyword="false"
        size="small"
        placeholder="单位"
        style="width: 72px"
        @update:model-value="onUnitChange"
      >
        <el-option v-for="u in UNIT_OPTIONS" :key="u" :label="u" :value="u" />
      </el-select>
    </div>
    <div class="spec-preset-row">
      <button
        v-for="p in PRESETS"
        :key="p.label"
        type="button"
        class="preset-chip"
        :class="{ 'is-active': Number(quantity) === p.qty && unit === p.unit }"
        @click="applyPreset(p)"
      >
        {{ p.label }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
const UNIT_OPTIONS = ["g", "kg", "ml", "L", "袋", "瓶", "桶", "盒"];

const PRESETS: Array<{ label: string; qty: number; unit: string }> = [
  { label: "1g", qty: 1, unit: "g" },
  { label: "5g", qty: 5, unit: "g" },
  { label: "10g", qty: 10, unit: "g" },
  { label: "20g", qty: 20, unit: "g" },
  { label: "50g", qty: 50, unit: "g" },
  { label: "100g", qty: 100, unit: "g" },
  { label: "300g", qty: 300, unit: "g" },
  { label: "500g", qty: 500, unit: "g" },
  { label: "1kg", qty: 1, unit: "kg" },
  { label: "25kg", qty: 25, unit: "kg" },
  { label: "10ml", qty: 10, unit: "ml" },
  { label: "50ml", qty: 50, unit: "ml" },
  { label: "100ml", qty: 100, unit: "ml" },
  { label: "500ml", qty: 500, unit: "ml" },
];

const props = withDefaults(
  defineProps<{
    quantity: number;
    unit: string;
    step?: number;
  }>(),
  {
    step: 1,
  },
);

const emit = defineEmits<{
  (e: "update:quantity", value: number): void;
  (e: "update:unit", value: string): void;
}>();

function onQtyChange(val: number | undefined) {
  emit("update:quantity", val && val > 0 ? val : 0.0001);
}

function onUnitChange(val: string) {
  emit("update:unit", (val || "").trim().slice(0, 20));
}

function applyPreset(p: { qty: number; unit: string }) {
  emit("update:quantity", p.qty);
  emit("update:unit", p.unit);
}
</script>

<style scoped>
.spec-qty-input {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.spec-qty-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.spec-preset-row {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
}
.preset-chip {
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  color: var(--xc-text-muted);
  font-size: 11px;
  line-height: 16px;
  padding: 0 5px;
  border-radius: 3px;
  cursor: pointer;
  transition: all 0.12s ease;
}
.preset-chip:hover {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
}
.preset-chip.is-active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary);
  color: #fff;
}
</style>
