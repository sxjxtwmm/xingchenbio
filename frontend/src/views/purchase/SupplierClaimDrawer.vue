<template>
  <component
    :is="standalone ? 'div' : 'el-drawer'"
    v-bind="
      standalone
        ? { class: 'page-card' }
        : { modelValue, title: '供应商索赔与核销', size: '90%' }
    "
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <div class="cl-wrap">
      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <el-select v-model="query.supplier_id" placeholder="供应商" clearable filterable style="width: 195px" @change="search">
            <el-option
              v-for="s in appStore.suppliers"
              :key="s.id"
              :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
              :value="s.id"
            />
          </el-select>
          <el-select v-model="query.status" placeholder="状态" clearable style="width: 135px" @change="search">
            <el-option v-for="(cfg, key) in SUPPLIER_CLAIM_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
          </el-select>
          <el-select v-model="query.claim_type" placeholder="索赔类型" clearable style="width: 135px" @change="search">
            <el-option v-for="(label, key) in SUPPLIER_CLAIM_TYPE_MAP" :key="key" :label="label" :value="key" />
          </el-select>
          <el-input v-model="query.keyword" placeholder="索赔单号 / 原因 / 凭证号" clearable style="width: 215px" @keyup.enter="search" />
          <el-button type="primary" @click="search">查询</el-button>
        </div>
        <div class="page-toolbar-actions">
          <el-button v-perm="'claim:manage'" type="primary" icon="Plus" @click="openCreate">新建索赔</el-button>
        </div>
      </div>

      <ConfigurableTable
        table-key="purchase.claim"
        :data="rows"
        v-loading="loading"
        stripe
        size="small"
        :action-default-width="200"
        empty-text="暂无供应商索赔记录"
      >
        <el-table-column prop="claim_no" label="索赔单号" min-width="160" class-name="mono" />
        <el-table-column label="供应商" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
        </el-table-column>
        <el-table-column label="类型" width="115" align="center">
          <template #default="{ row }">
            <el-tag size="small" type="info">{{ SUPPLIER_CLAIM_TYPE_MAP[row.claim_type] || row.claim_type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="索赔金额" width="120" align="right" class-name="tabular">
          <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
        </el-table-column>
        <el-table-column label="已核销" width="120" align="right" class-name="tabular">
          <template #default="{ row }">
            <span class="settled">{{ formatMoney(row.settled_amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="待核销" width="120" align="right" class-name="tabular">
          <template #default="{ row }">
            <b :class="{ outstanding: outstandingOf(row) > 0 }">{{ formatMoney(outstandingOf(row)) }}</b>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="SUPPLIER_CLAIM_STATUS_MAP[row.status]?.type || 'info'" size="small">
              {{ SUPPLIER_CLAIM_STATUS_MAP[row.status]?.label || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="原因" min-width="180" show-overflow-tooltip prop="reason" />
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row.id)">详情/流水</el-button>
            <el-button
              v-if="(row.status === 'OPEN' || row.status === 'PARTIAL') && authStore.hasPerm('claim:settle')"
              link
              type="success"
              size="small"
              @click="openSettle(row)"
            >
              核销
            </el-button>
            <el-button
              v-if="row.status === 'OPEN' && authStore.hasPerm('claim:manage')"
              link
              type="danger"
              size="small"
              :loading="rowLock.isBusy(row.id)"
              @click="doCancel(row.id)"
            >
              作废
            </el-button>
          </template>
        </el-table-column>
      </ConfigurableTable>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.page_size"
          :page-sizes="[20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="search"
        />
      </div>
    </div>

    <!-- 新建索赔 -->
    <el-dialog v-model="createVisible" title="新建供应商索赔" width="620px" append-to-body>
      <el-form :model="form" label-width="104px">
        <el-form-item label="供应商" required>
          <el-select v-model="form.supplier_id" filterable style="width: 100%" @change="onSupplierChange">
            <el-option
              v-for="s in appStore.activeSuppliers"
              :key="s.id"
              :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="索赔类型">
              <el-select v-model="form.claim_type" style="width: 100%">
                <el-option v-for="(label, key) in SUPPLIER_CLAIM_TYPE_MAP" :key="key" :label="label" :value="key" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="索赔金额" required>
              <el-input-number v-model="form.amount" :min="0.01" :precision="2" :controls="false" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="关联退供单">
          <el-select
            v-model="form.purchase_return_id"
            clearable
            filterable
            style="width: 100%"
            placeholder="选填，质量退货索赔可关联"
            @change="onReturnChange"
          >
            <el-option
              v-for="r in returnOptions"
              :key="r.id"
              :label="`${r.return_no}（${PURCHASE_RETURN_STATUS_MAP[r.status]?.label || r.status}）`"
              :value="r.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="关联采购单">
          <el-select v-model="form.purchase_order_id" clearable filterable style="width: 100%" placeholder="选填">
            <el-option v-for="p in purchaseOptions" :key="p.id" :label="p.purchase_no" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="索赔原因" required>
          <el-input v-model="form.reason" type="textarea" :rows="2" maxlength="500" placeholder="如：批次含量不达标，协商赔偿/扣款金额" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">提交索赔</el-button>
      </template>
    </el-dialog>

    <!-- 核销 -->
    <el-dialog v-model="settleVisible" title="索赔核销" width="520px" append-to-body @closed="onSettleClosed">
      <el-alert
        v-if="settleIdem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        class="settle-tip"
        :title="settleIdem.conflictNotice.value"
      />
      <el-alert
        v-if="settleTarget"
        type="info"
        :closable="false"
        class="settle-tip"
        :title="`${settleTarget.claim_no}：索赔 ${formatMoney(settleTarget.amount)}，待核销 ${formatMoney(outstandingOf(settleTarget))}`"
      />
      <el-form label-width="92px">
        <el-form-item label="本次金额" required>
          <el-input-number v-model="settleForm.amount" :min="0.01" :max="settleMax" :precision="2" :controls="false" style="width: 100%" />
        </el-form-item>
        <el-form-item label="核销方式">
          <el-select v-model="settleForm.method" style="width: 100%">
            <el-option v-for="(label, key) in CLAIM_SETTLE_METHOD_MAP" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="凭证/单号">
          <el-input v-model="settleForm.ref_no" maxlength="64" placeholder="采购单号 / 对账单号 / 收款凭证号（选填）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="settleForm.remark" type="textarea" :rows="2" maxlength="255" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="settleVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitSettle">确认核销</el-button>
      </template>
    </el-dialog>

    <!-- 详情/流水 -->
    <el-dialog v-model="detailVisible" :title="`索赔详情 - ${detail?.claim_no || ''}`" width="740px" append-to-body>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="供应商">{{ appStore.supplierName(detail.supplier_id, detail.supplier_name) }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="SUPPLIER_CLAIM_STATUS_MAP[detail.status]?.type || 'info'" size="small">
                {{ SUPPLIER_CLAIM_STATUS_MAP[detail.status]?.label || detail.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="索赔金额">{{ formatMoney(detail.amount) }}</el-descriptions-item>
            <el-descriptions-item label="已核销">{{ formatMoney(detail.settled_amount) }}</el-descriptions-item>
            <el-descriptions-item label="原因" :span="2">{{ detail.reason || "-" }}</el-descriptions-item>
            <el-descriptions-item v-if="detail.return_no" label="关联退供单">{{ detail.return_no }}</el-descriptions-item>
            <el-descriptions-item v-if="detail.purchase_no" label="关联采购单">{{ detail.purchase_no }}</el-descriptions-item>
          </el-descriptions>
          <h4 class="flow-title">核销流水</h4>
          <el-table :data="detail.settlements || []" border size="small">
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="金额" width="120" align="right">
              <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
            </el-table-column>
            <el-table-column label="方式" width="130">
              <template #default="{ row }">{{ CLAIM_SETTLE_METHOD_MAP[row.method] || row.method }}</template>
            </el-table-column>
            <el-table-column prop="ref_no" label="凭证/单号" min-width="140" show-overflow-tooltip />
            <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-dialog>
  </component>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { purchaseApi, purchaseReturnApi, supplierClaimApi } from "@/api/purchase";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { PURCHASE_ORDER_VIEW_PERMS, PURCHASE_RETURN_VIEW_PERMS } from "@/constants/permissions";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { PurchaseOrder, PurchaseReturnOrder, SupplierClaim, SupplierClaimType } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  CLAIM_SETTLE_METHOD_MAP,
  formatDateTime,
  formatMoney,
  PURCHASE_RETURN_STATUS_MAP,
  SUPPLIER_CLAIM_STATUS_MAP,
  SUPPLIER_CLAIM_TYPE_MAP,
} from "@/utils/format";

const props = withDefaults(
  defineProps<{
    modelValue?: boolean;
    standalone?: boolean;
  }>(),
  {
    modelValue: true,
    standalone: false,
  },
);
const emit = defineEmits<{ (e: "update:modelValue", v: boolean): void }>();

const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const optionsLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();
const settleIdem = useIdempotencyToken("claim_settle");

const loading = ref(false);
const submitting = ref(false);
const rows = ref<SupplierClaim[]>([]);
const total = ref(0);
const query = reactive({
  page: 1,
  page_size: 20,
  supplier_id: undefined as number | undefined,
  status: "",
  claim_type: "",
  keyword: "",
});

const createVisible = ref(false);
const settleVisible = ref(false);
const detailVisible = ref(false);
const detailLoading = ref(false);
const returnOptions = ref<PurchaseReturnOrder[]>([]);
const purchaseOptions = ref<PurchaseOrder[]>([]);
const settleTarget = ref<SupplierClaim | null>(null);
const detail = ref<SupplierClaim | null>(null);

const form = reactive({
  supplier_id: undefined as number | undefined,
  claim_type: "DEDUCT" as SupplierClaimType,
  amount: 1,
  reason: "",
  purchase_return_id: undefined as number | undefined,
  purchase_order_id: undefined as number | undefined,
  remark: "",
});

const settleForm = reactive({
  amount: 0,
  method: "PURCHASE_DEDUCT" as "PURCHASE_DEDUCT" | "CASH_RECEIVED" | "CREDIT_OFFSET",
  ref_no: "",
  remark: "",
});

const settleMax = computed(() => (settleTarget.value ? outstandingOf(settleTarget.value) : 0));

function outstandingOf(row: SupplierClaim): number {
  if (row.outstanding_amount != null) return Number(row.outstanding_amount);
  return Math.max(Number(row.amount || 0) - Number(row.settled_amount || 0), 0);
}

async function initList() {
  if (!appStore.suppliers.length) await appStore.loadBaseOptions();
  search();
}

watch(
  () => props.modelValue,
  (open) => {
    if (!props.standalone && open) initList();
  },
);

onMounted(() => {
  if (props.standalone) initList();
});

async function load() {
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await supplierClaimApi.list(
      {
        page: query.page,
        page_size: query.page_size,
        supplier_id: query.supplier_id,
        status: query.status || undefined,
        claim_type: query.claim_type || undefined,
        keyword: query.keyword.trim() || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    rows.value = res.items;
    total.value = res.pagination.total;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) loading.value = false;
  }
}

function search() {
  query.page = 1;
  load();
}

async function onSupplierChange() {
  optionsLoader.cancel();
  form.purchase_return_id = undefined;
  form.purchase_order_id = undefined;
  returnOptions.value = [];
  purchaseOptions.value = [];
  if (!form.supplier_id) return;

  const canListReturns = authStore.hasAnyPerm(PURCHASE_RETURN_VIEW_PERMS);
  const canListPos = authStore.hasAnyPerm(PURCHASE_ORDER_VIEW_PERMS);
  const { seq, signal } = optionsLoader.next();
  const [returns, pos] = await Promise.all([
    canListReturns
      ? purchaseReturnApi.list({ supplier_id: form.supplier_id, page: 1, page_size: 100 }, { silent: true, signal }).catch(() => null)
      : Promise.resolve(null),
    canListPos
      ? purchaseApi.list({ supplier_id: form.supplier_id, page: 1, page_size: 100 }, { silent: true, signal }).catch(() => null)
      : Promise.resolve(null),
  ]);
  if (!optionsLoader.isLatest(seq)) return;
  if (returns) {
    returnOptions.value = returns.items.filter(
      (r) => r.status !== "CANCELLED" && r.status !== "REJECTED",
    );
  }
  if (pos) {
    purchaseOptions.value = pos.items.filter((p) => p.status !== 4);
  }
}

function onReturnChange(returnId: number | undefined) {
  if (!returnId) return;
  const matched = returnOptions.value.find((r) => r.id === returnId);
  if (matched?.purchase_order_id) {
    form.purchase_order_id = matched.purchase_order_id;
  }
}

function openCreate() {
  form.supplier_id = undefined;
  form.claim_type = "DEDUCT";
  form.amount = 1;
  form.reason = "";
  form.purchase_return_id = undefined;
  form.purchase_order_id = undefined;
  form.remark = "";
  returnOptions.value = [];
  purchaseOptions.value = [];
  createVisible.value = true;
}

async function submitCreate() {
  if (!form.supplier_id) {
    ElMessage.warning("请选择供应商");
    return;
  }
  if (!(Number(form.amount) > 0)) {
    ElMessage.warning("索赔金额必须大于 0");
    return;
  }
  if (!form.reason.trim()) {
    ElMessage.warning("请填写索赔原因");
    return;
  }
  submitting.value = true;
  try {
    await supplierClaimApi.create({
      supplier_id: form.supplier_id,
      claim_type: form.claim_type,
      amount: form.amount,
      reason: form.reason.trim(),
      purchase_return_id: form.purchase_return_id ?? null,
      purchase_order_id: form.purchase_order_id ?? null,
      remark: form.remark.trim(),
    });
    ElMessage.success("索赔单已创建");
    createVisible.value = false;
    search();
  } catch {
    // Handled by interceptor
  } finally {
    submitting.value = false;
  }
}

function openSettle(row: SupplierClaim) {
  settleTarget.value = row;
  settleForm.amount = Number(outstandingOf(row).toFixed(2));
  settleForm.method = "PURCHASE_DEDUCT";
  settleForm.ref_no = "";
  settleForm.remark = "";
  const bizKey = `claim_settle_${row.id}`;
  settleIdem.reset(bizKey);
  settleIdem.prefetch(bizKey);
  settleVisible.value = true;
}

function onSettleClosed() {
  settleIdem.reset("claim_settle");
}

async function submitSettle() {
  if (!settleTarget.value) return;
  const amount = Number(settleForm.amount);
  if (!(amount > 0)) {
    ElMessage.warning("核销金额必须大于 0");
    return;
  }
  if (amount > outstandingOf(settleTarget.value) + 1e-9) {
    ElMessage.error("本次核销不能超过待核销金额");
    return;
  }
  submitting.value = true;
  try {
    const bizKey = `claim_settle_${settleTarget.value.id}`;
    const key = await settleIdem.ensure(bizKey).catch(() => "");
    await supplierClaimApi.settle(settleTarget.value.id, {
      amount,
      method: settleForm.method,
      ref_no: settleForm.ref_no.trim(),
      remark: settleForm.remark.trim(),
      idempotency_key: key || undefined,
    });
    settleIdem.reset("claim_settle");
    ElMessage.success("核销成功");
    settleVisible.value = false;
    load();
  } catch (err) {
    settleIdem.handleSubmitError(err);
  } finally {
    submitting.value = false;
  }
}

async function openDetail(id: number) {
  detailVisible.value = true;
  detailLoading.value = true;
  detail.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const res = await supplierClaimApi.get(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    detail.value = res;
  } catch {
    if (detailLoader.isLatest(seq)) detailVisible.value = false;
  } finally {
    if (detailLoader.isLatest(seq)) detailLoading.value = false;
  }
}

async function doCancel(id: number) {
  await rowLock.runLocked(id, async () => {
    if (!(await confirmAction("作废后该索赔单不可再核销，确认作废？", "作废索赔"))) return;
    try {
      await supplierClaimApi.cancel(id);
      ElMessage.success("已作废");
      await load();
    } catch {
      // Handled by interceptor
    }
  });
}
</script>

<style scoped>
.cl-wrap {
  padding: 0 4px;
}
.settled {
  color: var(--el-text-color-secondary);
}
.outstanding {
  color: var(--el-color-danger);
}
.pager {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
}
.settle-tip {
  margin-bottom: 14px;
}
.flow-title {
  margin: 16px 0 8px;
  font-size: 14px;
}
</style>
