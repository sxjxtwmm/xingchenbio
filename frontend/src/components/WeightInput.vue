<template>
  <div class="weight-input" :class="{ 'is-compact': compact }">
    <div class="weight-input-row">
      <el-input-number
        :model-value="modelValue"
        :min="currentUnit === 'g' ? 0.1 : 0.0001"
        :step="currentUnit === 'g' ? 10 : 1"
        :precision="currentUnit === 'g' ? 1 : 4"
        :size="compact ? 'small' : 'default'"
        controls-position="right"
        :placeholder="placeholder"
        :style="{ width: compact ? '96px' : '150px' }"
        @update:model-value="onValueChange"
      />
      <el-select
        :model-value="currentUnit"
        :size="compact ? 'small' : 'default'"
        style="width: 66px"
        @update:model-value="onUnitChange"
      >
        <el-option label="g" value="g" />
        <el-option label="kg" value="kg" />
      </el-select>
      <span v-if="!compact && previewKgText" class="weight-equiv tabular">
        ≈ {{ previewKgText }} kg（入库时由后端换算）
      </span>
    </div>
    <div class="weight-preset-row">
      <button
        v-for="p in WEIGHT_PRESETS"
        :key="p.label"
        type="button"
        class="weight-chip"
        :class="{ 'is-active': isPresetActive(p) }"
        @click="applyPreset(p)"
      >
        {{ p.label }}
      </button>
    </div>
  </div>
</template>

<script lang="ts">
export type WeightUnit = "g" | "kg";

export interface WeightPreset {
  label: string;
  value: number;
  unit: WeightUnit;
}

export const WEIGHT_PRESETS: WeightPreset[] = [
  { label: "1g", value: 1, unit: "g" },
  { label: "5g", value: 5, unit: "g" },
  { label: "10g", value: 10, unit: "g" },
  { label: "20g", value: 20, unit: "g" },
  { label: "50g", value: 50, unit: "g" },
  { label: "100g", value: 100, unit: "g" },
  { label: "300g", value: 300, unit: "g" },
  { label: "500g", value: 500, unit: "g" },
  { label: "1kg", value: 1, unit: "kg" },
  { label: "25kg", value: 25, unit: "kg" },
];
</script>

<script setup lang="ts">
import { computed, ref, watch } from "vue";

const props = withDefaults(
  defineProps<{
    /** Raw weight numeric value in the selected `unit` (g or kg); backend authoritatively converts to kg. */
    modelValue: number | undefined;
    /** Weight unit (`kg` or `g`), synced via `v-model:unit`. */
    unit?: WeightUnit;
    placeholder?: string;
    compact?: boolean;
  }>(),
  {
    unit: "kg",
    placeholder: "填写重量",
    compact: false,
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: number | undefined): void;
  (e: "update:unit", value: WeightUnit): void;
}>();

const currentUnit = ref<WeightUnit>(props.unit || "kg");

watch(
  () => props.unit,
  (val) => {
    if (val && val !== currentUnit.value) {
      currentUnit.value = val;
    }
  },
);

const previewKgText = computed<string>(() => {
  if (currentUnit.value !== "g" || !props.modelValue || props.modelValue <= 0) return "";
  const kg = Math.round((props.modelValue / 1000) * 10000) / 10000;
  return String(kg);
});

function onValueChange(val: number | undefined) {
  if (val === undefined || val === null || Number.isNaN(val) || val <= 0) {
    emit("update:modelValue", undefined);
    return;
  }
  emit("update:modelValue", val);
}

function onUnitChange(val: WeightUnit) {
  currentUnit.value = val;
  emit("update:unit", val);
}

function isPresetActive(preset: WeightPreset): boolean {
  if (props.modelValue === undefined || props.modelValue === null) return false;
  return currentUnit.value === preset.unit && Math.abs(props.modelValue - preset.value) < 1e-6;
}

function applyPreset(p: WeightPreset) {
  currentUnit.value = p.unit;
  emit("update:unit", p.unit);
  emit("update:modelValue", p.value);
}
</script>

<style scoped>
.weight-input {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
}
.weight-input-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.weight-equiv {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.weight-preset-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.weight-input.is-compact .weight-preset-row {
  gap: 3px;
}
.weight-chip {
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  color: var(--xc-text-muted);
  font-size: 11px;
  line-height: 18px;
  padding: 0 6px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.12s ease;
}
.weight-input.is-compact .weight-chip {
  line-height: 16px;
  padding: 0 5px;
}
.weight-chip:hover {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
}
.weight-chip.is-active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary);
  color: #ffffff;
}
</style>
