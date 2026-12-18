<template>
  <div class="weight-input" :class="{ 'is-compact': compact }">
    <div class="weight-input-row">
      <el-input-number
        :model-value="displayValue"
        :min="unit === 'g' ? 0.1 : 0.0001"
        :step="unit === 'g' ? 10 : 1"
        :precision="unit === 'g' ? 1 : 4"
        :size="compact ? 'small' : 'default'"
        controls-position="right"
        :placeholder="placeholder"
        :style="{ width: compact ? '96px' : '150px' }"
        @update:model-value="onDisplayChange"
      />
      <el-select
        v-model="unit"
        :size="compact ? 'small' : 'default'"
        style="width: 66px"
        @change="onUnitSwitch"
      >
        <el-option label="g" value="g" />
        <el-option label="kg" value="kg" />
      </el-select>
      <span v-if="!compact && modelValue && unit === 'g'" class="weight-equiv tabular">
        = {{ formatKgNumber(modelValue) }} kg
      </span>
    </div>
    <div class="weight-preset-row">
      <button
        v-for="p in WEIGHT_PRESETS"
        :key="p.label"
        type="button"
        class="weight-chip"
        :class="{ 'is-active': isPresetActive(p.kg) }"
        @click="applyPreset(p)"
      >
        {{ p.label }}
      </button>
    </div>
  </div>
</template>

<script lang="ts">
export interface WeightPreset {
  label: string;
  value: number;
  unit: "g" | "kg";
  kg: number;
}

export const WEIGHT_PRESETS: WeightPreset[] = [
  { label: "1g", value: 1, unit: "g", kg: 0.001 },
  { label: "5g", value: 5, unit: "g", kg: 0.005 },
  { label: "10g", value: 10, unit: "g", kg: 0.01 },
  { label: "20g", value: 20, unit: "g", kg: 0.02 },
  { label: "50g", value: 50, unit: "g", kg: 0.05 },
  { label: "100g", value: 100, unit: "g", kg: 0.1 },
  { label: "300g", value: 300, unit: "g", kg: 0.3 },
  { label: "500g", value: 500, unit: "g", kg: 0.5 },
  { label: "1kg", value: 1, unit: "kg", kg: 1 },
  { label: "25kg", value: 25, unit: "kg", kg: 25 },
];
</script>

<script setup lang="ts">
import { computed, ref, watch } from "vue";

const props = withDefaults(
  defineProps<{
    /** Weight in kilograms (kg), 4-decimal precision (0.0001 kg = 0.1 g). */
    modelValue: number | undefined;
    placeholder?: string;
    compact?: boolean;
  }>(),
  {
    placeholder: "填写重量",
    compact: false,
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: number | undefined): void;
}>();

const unit = ref<"g" | "kg">(
  props.modelValue !== undefined && props.modelValue > 0 && props.modelValue < 1 ? "g" : "kg",
);

watch(
  () => props.modelValue,
  (val) => {
    if (val !== undefined && val > 0 && val < 1 && unit.value === "kg") {
      // Auto-switch to g when external value is sub-kilogram (e.g. 0.005 kg -> 5 g)
      if (Math.round(val * 1000 * 10) / 10 >= 0.1) {
        unit.value = "g";
      }
    }
  },
);

const displayValue = computed<number | undefined>(() => {
  if (props.modelValue === undefined || props.modelValue === null || Number.isNaN(props.modelValue)) {
    return undefined;
  }
  if (unit.value === "g") {
    return Math.round(props.modelValue * 1000 * 10) / 10;
  }
  return Math.round(props.modelValue * 10000) / 10000;
});

function roundKg(val: number): number {
  return Math.round(val * 10000) / 10000;
}

function formatKgNumber(kg: number): string {
  return String(roundKg(kg));
}

function onDisplayChange(val: number | undefined) {
  if (val === undefined || val === null || Number.isNaN(val) || val <= 0) {
    emit("update:modelValue", undefined);
    return;
  }
  const kg = unit.value === "g" ? roundKg(val / 1000) : roundKg(val);
  emit("update:modelValue", kg > 0 ? kg : 0.0001);
}

function onUnitSwitch() {
  // Keep physical weight unchanged when user toggles g <-> kg
}

function isPresetActive(presetKg: number): boolean {
  if (props.modelValue === undefined || props.modelValue === null) return false;
  return Math.abs(props.modelValue - presetKg) < 0.00005;
}

function applyPreset(p: WeightPreset) {
  unit.value = p.unit;
  emit("update:modelValue", p.kg);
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
