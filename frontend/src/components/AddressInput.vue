<template>
  <div class="xc-address-input" :class="layout === 'stack' ? 'is-stack' : 'is-inline'">
    <el-cascader
      v-model="selectedRegion"
      :options="regionOptions"
      :props="cascaderProps"
      :placeholder="regionPlaceholder"
      :disabled="disabled"
      :size="size"
      clearable
      filterable
      class="xc-address-cascader"
      @change="onRegionChange"
    />
    <el-input
      v-model="detailText"
      :placeholder="detailPlaceholder"
      :disabled="disabled"
      :size="size"
      clearable
      class="xc-address-detail"
      @input="onDetailInput"
      @clear="onDetailInput"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { pcaTextArr } from "element-china-area-data";

interface AreaOption {
  value: string;
  label: string;
  children?: AreaOption[];
}

const regionOptions = pcaTextArr as unknown as AreaOption[];

const cascaderProps = {
  expandTrigger: "hover" as const,
  value: "value",
  label: "label",
  children: "children",
};

const props = withDefaults(
  defineProps<{
    modelValue?: string;
    layout?: "inline" | "stack";
    regionPlaceholder?: string;
    detailPlaceholder?: string;
    disabled?: boolean;
    size?: "large" | "default" | "small";
  }>(),
  {
    modelValue: "",
    layout: "inline",
    regionPlaceholder: "请选择 省 / 市 / 区县",
    detailPlaceholder: "详细街道、门牌号、工业园等（选填）",
    disabled: false,
    size: "default",
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: string): void;
  (e: "change", value: string): void;
}>();

const selectedRegion = ref<string[]>([]);
const detailText = ref("");
let lastEmitted = "";

function formatOutput(region: string[], detail: string): string {
  const cleanRegion = (region || []).filter((seg, idx, arr) => {
    if (!seg) return false;
    // Omit redundant "市辖区" middle segment for direct-controlled municipalities (e.g. 北京市 朝阳区)
    if (idx === 1 && seg === "市辖区" && arr.length === 3) return false;
    return true;
  });
  const parts = [...cleanRegion];
  const cleanDetail = (detail || "").trim();
  if (cleanDetail) {
    parts.push(cleanDetail);
  }
  return parts.join(" ");
}

function consumePrefix(text: string, prefix: string): string | null {
  if (!text.startsWith(prefix)) return null;
  return text.slice(prefix.length).trimStart();
}

function parseAddress(raw: string): { region: string[]; detail: string } {
  const trimmed = (raw || "").trim();
  if (!trimmed) {
    return { region: [], detail: "" };
  }

  for (const prov of regionOptions) {
    const afterProv = consumePrefix(trimmed, prov.label);
    if (afterProv === null) continue;

    if (!prov.children?.length) {
      return { region: [prov.value], detail: afterProv };
    }

    for (const city of prov.children) {
      const afterCity = consumePrefix(afterProv, city.label);
      if (afterCity !== null) {
        if (city.children?.length) {
          for (const dist of city.children) {
            const afterDist = consumePrefix(afterCity, dist.label);
            if (afterDist !== null) {
              return { region: [prov.value, city.value, dist.value], detail: afterDist };
            }
          }
        }
        return { region: [prov.value, city.value], detail: afterCity };
      }

      // Support omitted "市辖区" format (e.g. "北京市 朝阳区 建国路88号")
      if (city.label === "市辖区" && city.children?.length) {
        for (const dist of city.children) {
          const afterDist = consumePrefix(afterProv, dist.label);
          if (afterDist !== null) {
            return { region: [prov.value, city.value, dist.value], detail: afterDist };
          }
        }
      }
    }

    return { region: [prov.value], detail: afterProv };
  }

  // Legacy unstructured address: keep intact inside detail field
  return { region: [], detail: trimmed };
}

watch(
  () => props.modelValue,
  (val) => {
    const incoming = val || "";
    if (incoming === lastEmitted) return;
    const parsed = parseAddress(incoming);
    selectedRegion.value = parsed.region;
    detailText.value = parsed.detail;
    lastEmitted = incoming;
  },
  { immediate: true },
);

function emitCombined() {
  const out = formatOutput(selectedRegion.value || [], detailText.value);
  lastEmitted = out;
  emit("update:modelValue", out);
  emit("change", out);
}

function onRegionChange() {
  if (!Array.isArray(selectedRegion.value)) {
    selectedRegion.value = [];
  }
  emitCombined();
}

function onDetailInput() {
  emitCombined();
}
</script>

<style scoped>
.xc-address-input {
  width: 100%;
  display: flex;
  gap: 8px;
}

.xc-address-input.is-inline {
  flex-direction: row;
  align-items: center;
}

.xc-address-input.is-inline .xc-address-cascader {
  width: 240px;
  flex-shrink: 0;
}

.xc-address-input.is-inline .xc-address-detail {
  flex: 1;
  min-width: 0;
}

.xc-address-input.is-stack {
  flex-direction: column;
}

.xc-address-input.is-stack .xc-address-cascader,
.xc-address-input.is-stack .xc-address-detail {
  width: 100%;
}

@media (max-width: 680px) {
  .xc-address-input.is-inline {
    flex-direction: column;
    align-items: stretch;
  }

  .xc-address-input.is-inline .xc-address-cascader {
    width: 100%;
  }
}
</style>
