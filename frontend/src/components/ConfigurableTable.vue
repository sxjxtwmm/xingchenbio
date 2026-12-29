<script setup lang="ts">
import {
  Comment,
  Fragment,
  cloneVNode,
  computed,
  h,
  nextTick,
  onMounted,
  ref,
  watch,
  useAttrs,
  useSlots,
  type VNode,
} from "vue";
import { ElTable } from "element-plus";
import TableColumnSettings from "./TableColumnSettings.vue";
import {
  useTableColumnPreferences,
  type TableColumnAlign,
  type TableColumnPreference,
} from "@/composables/useTableColumnPreferences";

interface AutoColumnPreference extends TableColumnPreference {
  sizeMode: "width" | "minWidth";
}

const props = withDefaults(
  defineProps<{
    tableKey: string;
    actionDefaultWidth?: number;
    injectToolbar?: boolean;
    defaultHiddenKeys?: string[];
    /** Optional explicit CSS selector or element for toolbar injection (avoids DOM scanning). */
    toolbarTarget?: string | HTMLElement | null;
  }>(),
  {
    actionDefaultWidth: 130,
    injectToolbar: true,
    defaultHiddenKeys: () => [],
    toolbarTarget: null,
  },
);

defineOptions({ inheritAttrs: false });

const attrs = useAttrs();
const slots = useSlots();
const tableRef = ref<{ $el?: HTMLElement } | null>(null);
const resolvedToolbarEl = ref<HTMLElement | null>(null);
const targetIsBareToolbar = ref(false);

const TRAILING_ACTION_LABELS = new Set(["操作", "审批"]);

function flattenVNodes(nodes: VNode[]): VNode[] {
  const result: VNode[] = [];
  nodes.forEach((node) => {
    if (!node || node.type === Comment) return;
    if (node.type === Fragment && Array.isArray(node.children)) {
      result.push(...flattenVNodes(node.children as VNode[]));
      return;
    }
    result.push(node);
  });
  return result;
}

function columnName(node: VNode): string {
  const type = node.type as { name?: string } | string | symbol;
  return typeof type === "object" && type && "name" in type ? String(type.name || "") : "";
}

function isTableColumn(node: VNode): boolean {
  const name = columnName(node);
  return name === "ElTableColumn" || name.endsWith("TableColumn");
}

function numericWidth(value: unknown): number | undefined {
  if (value === null || value === undefined || value === "") return undefined;
  const num = Number.parseFloat(String(value));
  return Number.isFinite(num) ? Math.round(num) : undefined;
}

function columnKey(node: VNode, index: number): string {
  const p = (node.props || {}) as Record<string, unknown>;
  return String(p.columnKey || p["column-key"] || p.prop || p.property || p.label || `column-${index}`);
}

function isActionColumn(node: VNode): boolean {
  const p = (node.props || {}) as Record<string, unknown>;
  const label = String(p.label || "");
  return TRAILING_ACTION_LABELS.has(label) || (p.fixed === "right" && !p.prop && !p.property);
}

function isLockedLeadingColumn(node: VNode): boolean {
  const p = (node.props || {}) as Record<string, unknown>;
  return (
    p.type === "selection" ||
    p.type === "index" ||
    p.type === "expand" ||
    p.fixed === "left" ||
    p.fixed === true
  );
}

function isLockedTrailingColumn(node: VNode): boolean {
  const p = (node.props || {}) as Record<string, unknown>;
  return isActionColumn(node) || p.fixed === "right";
}

function declaredAlign(propsObj: Record<string, unknown>): TableColumnAlign {
  const raw = propsObj.align;
  if (raw === "left" || raw === "center" || raw === "right") {
    return raw;
  }
  return "left";
}

function extractDefaults(nodes: VNode[]): AutoColumnPreference[] {
  return nodes
    .filter(
      (node) =>
        isTableColumn(node) &&
        !isActionColumn(node) &&
        !isLockedLeadingColumn(node) &&
        !isLockedTrailingColumn(node),
    )
    .map((node, index) => {
      const p = (node.props || {}) as Record<string, unknown>;
      const key = columnKey(node, index);
      const fixedWidth = numericWidth(p.width);
      const minWidth = numericWidth(p.minWidth ?? p["min-width"]);
      return {
        key,
        label: String(p.label || p.prop || p.property || `列 ${index + 1}`),
        width: fixedWidth || minWidth || 110,
        visible: !props.defaultHiddenKeys.includes(key),
        align: declaredAlign(p),
        sizeMode: fixedWidth ? "width" : "minWidth",
      };
    });
}

const initialNodes = flattenVNodes((slots.default?.() || []) as VNode[]);
const initialDefaults = extractDefaults(initialNodes);
const initialTrailingNodes = initialNodes.filter(isActionColumn);
const hasInitialActionColumn = initialTrailingNodes.length > 0;
const initialActionWidth = hasInitialActionColumn
  ? initialTrailingNodes
      .map((node) => numericWidth((node.props || {}).width))
      .find((width): width is number => typeof width === "number") || props.actionDefaultWidth
  : undefined;

const { columns, visibleColumns, actionWidth, setColumnWidth, setActionWidth, resetColumns } =
  useTableColumnPreferences<AutoColumnPreference>(
    props.tableKey,
    initialDefaults,
    initialActionWidth,
  );

const sourceNodes = computed(() => flattenVNodes((slots.default?.() || []) as VNode[]));
const hasLiveActionColumn = computed(() => sourceNodes.value.some(isActionColumn));

watch(
  sourceNodes,
  (nodes) => {
    const latest = extractDefaults(nodes);
    const existingKeys = new Set(columns.value.map((column) => column.key));
    const missing = latest.filter((column) => !existingKeys.has(column.key));
    if (missing.length) columns.value = [...columns.value, ...missing];
  },
  { flush: "post" },
);

const orderSignature = computed(() =>
  visibleColumns.value.map((column) => column.key).join("|"),
);

function patchConfigurableColumn(node: VNode, index: number): VNode {
  const key = columnKey(node, index);
  const preference = visibleColumns.value.find((column) => column.key === key);
  if (!preference) return node;

  const originalProps = (node.props || {}) as Record<string, unknown>;
  const originallyFixedWidth = numericWidth(originalProps.width) !== undefined;
  const widthProps = originallyFixedWidth
    ? { width: preference.width }
    : { minWidth: preference.width, width: undefined };

  return cloneVNode(node, {
    ...originalProps,
    ...widthProps,
    columnKey: key,
    align: preference.align,
    headerAlign: preference.align,
    resizable: originalProps.resizable ?? true,
  });
}

function patchActionColumn(node: VNode): VNode {
  const originalProps = (node.props || {}) as Record<string, unknown>;
  const align = declaredAlign(originalProps) === "left" ? "center" : declaredAlign(originalProps);
  return cloneVNode(node, {
    width: actionWidth.value || props.actionDefaultWidth,
    columnKey: "__action__",
    fixed: originalProps.fixed ?? "right",
    align,
    headerAlign: align,
    resizable: originalProps.resizable ?? true,
  });
}

const tableChildren = computed<VNode[]>(() => {
  const leading: VNode[] = [];
  const trailing: VNode[] = [];
  const configurableByKey = new Map<string, { node: VNode; index: number }>();

  sourceNodes.value.forEach((node, index) => {
    if (!isTableColumn(node)) {
      leading.push(node);
      return;
    }
    if (isLockedLeadingColumn(node)) {
      leading.push(node);
      return;
    }
    if (isLockedTrailingColumn(node)) {
      trailing.push(isActionColumn(node) ? patchActionColumn(node) : node);
      return;
    }
    configurableByKey.set(columnKey(node, index), { node, index });
  });

  const orderedConfigurable = visibleColumns.value
    .map((column) => configurableByKey.get(column.key))
    .filter((item): item is { node: VNode; index: number } => Boolean(item))
    .map(({ node, index }) => patchConfigurableColumn(node, index));

  return [...leading, ...orderedConfigurable, ...trailing];
});

function handleHeaderDragend(
  newWidth: number,
  oldWidth: number,
  column: { columnKey?: string; property?: string; label?: string },
  event: MouseEvent,
) {
  const key = column.columnKey || column.property || column.label || "";
  if (key === "__action__" || TRAILING_ACTION_LABELS.has(column.label || "")) {
    setActionWidth(newWidth);
  } else if (key) {
    setColumnWidth(key, newWidth);
  }
  const externalHandler = attrs.onHeaderDragend as
    | ((nw: number, ow: number, col: unknown, ev: MouseEvent) => void)
    | undefined;
  externalHandler?.(newWidth, oldWidth, column, event);
}

function resolveToolbar(toolbar: HTMLElement): { el: HTMLElement; bare: boolean } {
  const actions = toolbar.querySelector<HTMLElement>(".page-toolbar-actions");
  if (actions) return { el: actions, bare: false };
  return { el: toolbar, bare: true };
}

function findToolbarTarget(): { el: HTMLElement; bare: boolean } | null {
  if (props.toolbarTarget) {
    const explicit =
      typeof props.toolbarTarget === "string"
        ? document.querySelector<HTMLElement>(props.toolbarTarget)
        : props.toolbarTarget;
    if (explicit) return resolveToolbar(explicit);
  }

  const root = (tableRef.value?.$el as HTMLElement | undefined) || null;
  if (!root) return null;

  // Bounded local lookup (max 2 parent levels) so multi-table pages never hijack sibling toolbars
  let current: HTMLElement | null = root.parentElement;
  for (let depth = 0; current && depth < 2; depth += 1, current = current.parentElement) {
    const directToolbar = Array.from(current.children).find((child) =>
      (child as HTMLElement).classList?.contains("page-toolbar"),
    ) as HTMLElement | undefined;

    if (directToolbar) return resolveToolbar(directToolbar);
  }
  return null;
}

onMounted(async () => {
  if (!props.injectToolbar) return;
  await nextTick();
  const target = findToolbarTarget();
  resolvedToolbarEl.value = target?.el || null;
  targetIsBareToolbar.value = target?.bare || false;
});

const renderConfiguredTable = () =>
  h(
    ElTable,
    {
      border: true,
      ...attrs,
      onHeaderDragend: handleHeaderDragend,
      ref: tableRef,
      key: orderSignature.value,
    },
    {
      ...slots,
      default: () => tableChildren.value,
    },
  );

defineExpose({ tableRef });
</script>

<template>
  <Teleport v-if="resolvedToolbarEl" :to="resolvedToolbarEl" defer>
    <div
      class="configurable-table-portal"
      :class="{ 'is-bare-toolbar': targetIsBareToolbar }"
    >
      <TableColumnSettings
        v-model="columns"
        :action-width="hasLiveActionColumn ? actionWidth : undefined"
        @update:action-width="actionWidth = $event"
        @reset="resetColumns"
      />
    </div>
  </Teleport>

  <div v-else-if="injectToolbar" class="configurable-table-fallback">
    <TableColumnSettings
      v-model="columns"
      :action-width="hasLiveActionColumn ? actionWidth : undefined"
      @update:action-width="actionWidth = $event"
      @reset="resetColumns"
    />
  </div>

  <component :is="renderConfiguredTable" />
</template>

<style scoped>
.configurable-table-portal {
  display: inline-flex;
  align-items: center;
}

.configurable-table-portal.is-bare-toolbar {
  margin-left: auto;
}

.configurable-table-fallback {
  display: flex;
  justify-content: flex-end;
  margin: 0 0 8px;
}
</style>
