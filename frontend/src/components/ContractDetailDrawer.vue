<template>
  <el-drawer
    :model-value="modelValue"
    :title="detail ? `合同详情 · ${detail.contract_no}` : '合同详情'"
    size="min(880px, 100vw)"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="contract-drawer-body">
      <template v-if="detail">
        <section class="drawer-header-card">
          <div class="header-top-row">
            <div class="header-identity">
              <el-tag :type="CONTRACT_DIRECTION_MAP[detail.direction]?.type || 'info'" size="small">
                {{ CONTRACT_DIRECTION_MAP[detail.direction]?.label || detail.direction }}
              </el-tag>
              <el-tag :type="CONTRACT_TYPE_MAP[detail.contract_type]?.type || 'info'" size="small" effect="plain">
                {{ CONTRACT_TYPE_MAP[detail.contract_type]?.label || detail.contract_type }}
              </el-tag>
              <el-tag :type="CONTRACT_STATUS_MAP[detail.status]?.type || 'info'" size="small">
                {{ CONTRACT_STATUS_MAP[detail.status]?.label || detail.status }}
              </el-tag>
              <el-tag v-if="detail.has_signed_file" type="success" size="small" effect="plain">
                扫描件已归档
              </el-tag>
              <el-tag v-if="detail.clauses_modified === 1" type="warning" size="small" effect="plain">
                已修改标准条款
              </el-tag>
            </div>
            <div class="header-amount tabular">
              <span class="header-amount-label">合同总额</span>
              <strong class="header-amount-val">{{ formatMoney(detail.total_amount) }}</strong>
            </div>
          </div>

          <h3 class="header-title">{{ detail.title }}</h3>

          <div class="header-meta-grid">
            <span>
              {{ detail.direction === "SALES" ? "客户" : "供应商" }}：
              <strong>{{ detail.counterparty_name || "-" }}</strong>
            </span>
            <span>我司主体：{{ detail.entity_name || "-" }}</span>
            <span>经办人：{{ detail.employee_name || "-" }}</span>
            <span>签约日：{{ detail.sign_date || "待签定" }}</span>
            <span v-if="detail.valid_until">有效期至：{{ detail.valid_until }}</span>
            <span>创建于：{{ formatDateTime(detail.created_at) }}</span>
          </div>
        </section>

        <el-alert
          v-if="detail.status === 'PENDING_REVIEW'"
          type="warning"
          show-icon
          :closable="false"
          :title="`待主管审核：${detail.approval_required_reasons || '触发风控复核规则'}`"
          :description="
            hasApprovePerm && !detail.can_approve
              ? '提示：制单人/提交人不可自审，请交由其他有审批权限的主管复核。'
              : undefined
          "
        />

        <el-alert
          v-if="detail.status === 'DRAFT' && detail.review_remark"
          type="warning"
          show-icon
          :closable="false"
          :title="`上次审核驳回意见：${detail.review_remark}`"
        />

        <el-alert
          v-if="detail.status === 'VOIDED'"
          type="error"
          show-icon
          :closable="false"
          :title="`合同已作废：${detail.void_reason || '无说明'}`"
        />

        <section class="action-bar">
          <div class="action-bar-left">
            <el-button
              v-if="detail.can_edit"
              type="primary"
              icon="Edit"
              @click="goEdit"
            >
              编辑草稿
            </el-button>
            <el-button
              v-if="detail.status === 'DRAFT' && hasWritePerm"
              type="success"
              :loading="acting"
              @click="handleSubmit"
            >
              提交定稿 / 送审
            </el-button>

            <el-button
              v-if="detail.can_approve"
              type="success"
              icon="Check"
              :loading="acting"
              @click="handleApprove"
            >
              审核通过
            </el-button>
            <el-button
              v-if="detail.status === 'PENDING_REVIEW' && hasApprovePerm"
              type="warning"
              plain
              :loading="acting"
              @click="openRejectDialog"
            >
              驳回至草稿
            </el-button>

            <el-button
              v-if="detail.status === 'APPROVED' && hasWritePerm"
              type="primary"
              plain
              :loading="acting"
              @click="handleMarkSent"
            >
              标记已发送对方
            </el-button>
            <el-button
              v-if="(detail.status === 'APPROVED' || detail.status === 'SENT') && hasWritePerm"
              type="success"
              :loading="acting"
              @click="openSignDialog"
            >
              标记双签生效
            </el-button>

            <el-button
              v-if="(detail.status === 'SIGNED' || detail.status === 'EXECUTING') && (hasWritePerm || hasApprovePerm)"
              type="success"
              plain
              :loading="acting"
              @click="handleComplete"
            >
              标记履约完成
            </el-button>

            <el-button
              v-if="canVoid"
              type="danger"
              plain
              :loading="acting"
              @click="openVoidDialog"
            >
              作废
            </el-button>
          </div>

          <div class="action-bar-right">
            <el-button icon="Printer" @click="goPrint">打印 / PDF</el-button>
            <el-button
              v-if="hasWritePerm"
              icon="CopyDocument"
              :loading="acting"
              @click="handleDuplicate"
            >
              复制草稿
            </el-button>
          </div>
        </section>

        <section v-if="canShowScanArchive" class="scan-card">
          <div class="scan-card-left">
            <div class="scan-card-title">
              <el-icon><Paperclip /></el-icon>
              <span>双签扫描件归档</span>
            </div>
            <div v-if="detail.has_signed_file" class="scan-file-meta">
              <span class="scan-file-name">{{ detail.signed_file_name }}</span>
              <span class="scan-file-size tabular">
                {{ formatFileSize(detail.signed_file_size) }}
              </span>
              <el-tag size="small" type="info" effect="plain">
                {{ detail.signed_file_mime === "application/pdf" ? "PDF" : "图片" }}
              </el-tag>
            </div>
            <div v-else class="scan-empty-hint">
              尚未归档盖章回传扫描件（支持 PDF / PNG / JPG / WEBP，最大 10MB）
            </div>
          </div>

          <div class="scan-card-actions">
            <el-button
              v-if="detail.has_signed_file"
              size="small"
              icon="View"
              :loading="previewLoading"
              @click="openScanPreview"
            >
              在线预览
            </el-button>
            <el-button
              v-if="detail.has_signed_file"
              size="small"
              icon="Download"
              :loading="downloadingScan"
              @click="downloadScan"
            >
              下载扫描件
            </el-button>
            <el-button
              v-if="hasWritePerm"
              size="small"
              type="primary"
              plain
              icon="Upload"
              @click="openUploadDialog"
            >
              {{ detail.has_signed_file ? "重新上传" : "上传扫描件" }}
            </el-button>
          </div>
        </section>

        <el-tabs v-model="activeTab" class="detail-tabs">
          <el-tab-pane label="合同正文预览" name="preview">
            <div class="sheet-stage">
              <ContractPreviewSheet :sheet="detail" />
            </div>
          </el-tab-pane>

          <el-tab-pane :label="linkedTabLabel" name="linked">
            <div class="exec-progress-card">
              <div class="exec-progress-head">
                <div class="exec-stat">
                  <span class="exec-label">已执行金额 / 合同总额</span>
                  <div class="exec-numbers tabular">
                    <strong>{{ formatMoney(detail.executed_amount) }}</strong>
                    <span class="exec-sep">/</span>
                    <span>{{ formatMoney(detail.total_amount) }}</span>
                    <span class="exec-rate">({{ Number(detail.execution_rate || 0).toFixed(1) }}%)</span>
                  </div>
                </div>
                <div class="exec-cta">
                  <el-button
                    v-if="canConvertToOrder"
                    type="primary"
                    icon="Plus"
                    @click="goCreateLinkedOrder"
                  >
                    转销售订单
                  </el-button>
                  <el-button
                    v-if="canConvertToPurchase"
                    type="primary"
                    icon="Plus"
                    @click="goCreateLinkedPurchase"
                  >
                    转采购单
                  </el-button>
                </div>
              </div>

              <el-progress
                :percentage="Math.min(100, Math.max(0, Number(detail.execution_rate || 0)))"
                :stroke-width="8"
                :show-text="false"
                color="var(--xc-primary)"
              />

              <div v-if="detail.source_order_id || detail.source_purchase_id" class="source-doc-row">
                <span class="exec-label">来源单据：</span>
                <el-button
                  v-if="detail.source_order_id"
                  link
                  type="primary"
                  size="small"
                  @click="goOrderDetail(detail.source_order_id)"
                >
                  销售订单 {{ detail.source_order_no || `#${detail.source_order_id}` }}
                </el-button>
                <el-button
                  v-if="detail.source_purchase_id"
                  link
                  type="primary"
                  size="small"
                  @click="goPurchaseDetail(detail.source_purchase_id)"
                >
                  采购单 {{ detail.source_purchase_no || `#${detail.source_purchase_id}` }}
                </el-button>
              </div>
            </div>

            <template v-if="detail.direction === 'SALES'">
              <el-empty
                v-if="!detail.orders?.length"
                description="暂未关联下游销售订单"
                :image-size="60"
              />
              <el-table v-else :data="detail.orders" size="small" border stripe>
                <el-table-column prop="order_no" label="订单号" min-width="165" class-name="mono">
                  <template #default="{ row }">
                    <el-button link type="primary" size="small" @click="goOrderDetail(row.id)">
                      {{ row.order_no }}
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column label="订单状态" width="110" align="center">
                  <template #default="{ row }">
                    <el-tag :type="ORDER_STATUS_MAP[row.order_status]?.type || 'info'" size="small">
                      {{ ORDER_STATUS_MAP[row.order_status]?.label || row.order_status }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="订单金额" width="120" align="right" class-name="tabular">
                  <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
                </el-table-column>
                <el-table-column label="付款状态" width="95" align="center">
                  <template #default="{ row }">
                    <el-tag :type="row.pay_status === 1 ? 'success' : 'warning'" size="small" effect="plain">
                      {{ row.pay_status === 1 ? "已收齐" : "待收款" }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="下单时间" width="155" class-name="tabular">
                  <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
                </el-table-column>
              </el-table>
            </template>

            <template v-else>
              <el-empty
                v-if="!detail.purchase_orders?.length"
                description="暂未关联下游采购单"
                :image-size="60"
              />
              <el-table v-else :data="detail.purchase_orders" size="small" border stripe>
                <el-table-column prop="purchase_no" label="采购单号" min-width="165" class-name="mono">
                  <template #default="{ row }">
                    <el-button link type="primary" size="small" @click="goPurchaseDetail(row.id)">
                      {{ row.purchase_no }}
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column label="入库状态" width="110" align="center">
                  <template #default="{ row }">
                    <el-tag :type="PURCHASE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                      {{ PURCHASE_STATUS_MAP[row.status]?.label || row.status }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="采购货款" width="120" align="right" class-name="tabular">
                  <template #default="{ row }">{{ formatMoney(row.total_amount) }}</template>
                </el-table-column>
                <el-table-column label="预计到货日" width="115" class-name="tabular">
                  <template #default="{ row }">{{ row.expect_arrive_date || "-" }}</template>
                </el-table-column>
                <el-table-column label="创建时间" width="155" class-name="tabular">
                  <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
                </el-table-column>
              </el-table>
            </template>
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>

    <el-dialog v-model="rejectDialog" title="驳回合同至草稿" width="440px" append-to-body>
      <el-input
        v-model="rejectRemark"
        type="textarea"
        :rows="3"
        maxlength="500"
        show-word-limit
        placeholder="请填写驳回修改意见（必填）"
      />
      <template #footer>
        <el-button @click="rejectDialog = false">取消</el-button>
        <el-button type="warning" :loading="acting" @click="confirmReject">确认驳回</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="signDialog" title="标记双方签章生效" width="440px" append-to-body>
      <el-form label-width="85px">
        <el-form-item label="签约日期">
          <el-date-picker
            v-model="signDateInput"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="默认使用当前合同签约日"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="signRemarkInput" maxlength="200" placeholder="选填，如原件寄回快递单号" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="signDialog = false">取消</el-button>
        <el-button type="primary" :loading="acting" @click="confirmMarkSigned">确认双签生效</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="voidDialog" title="作废合同" width="440px" append-to-body>
      <el-alert
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        title="作废后合同将不可恢复，且不可再关联下游单据。"
      />
      <el-input
        v-model="voidReason"
        type="textarea"
        :rows="3"
        maxlength="500"
        show-word-limit
        placeholder="请填写作废原因（必填）"
      />
      <template #footer>
        <el-button @click="voidDialog = false">取消</el-button>
        <el-button type="danger" :loading="acting" @click="confirmVoid">确认作废</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="uploadDialog" title="上传双签扫描件归档" width="460px" append-to-body>
      <div class="upload-dialog-body">
        <input
          ref="fileInputRef"
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp"
          class="hidden-file-input"
          @change="onFileSelected"
        />
        <div class="upload-dropzone" @click="triggerFilePick">
          <el-icon :size="26" class="upload-icon"><Upload /></el-icon>
          <div v-if="selectedFile" class="upload-selected">
            <strong>{{ selectedFile.name }}</strong>
            <span>{{ formatFileSize(selectedFile.size) }}</span>
          </div>
          <div v-else class="upload-placeholder">
            点击选择双签扫描件（PDF / PNG / JPG / WEBP，上限 10MB）
          </div>
        </div>

        <div
          v-if="detail && (detail.status === 'APPROVED' || detail.status === 'SENT')"
          class="upload-switch-row"
        >
          <el-switch v-model="uploadMarkSigned" />
          <span>上传归档后同时将合同状态标记为「已双签」</span>
        </div>
      </div>
      <template #footer>
        <el-button @click="uploadDialog = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!selectedFile"
          :loading="uploading"
          @click="confirmUploadScan"
        >
          确认上传归档
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="previewDialog"
      :title="`签章扫描件预览 · ${detail?.signed_file_name || ''}`"
      width="min(920px, 95vw)"
      top="4vh"
      append-to-body
      @closed="revokePreviewUrl"
    >
      <div class="scan-preview-wrap">
        <iframe
          v-if="previewBlobUrl && previewIsPdf"
          :src="previewBlobUrl"
          class="scan-preview-pdf"
          title="合同扫描件 PDF 预览"
        />
        <img
          v-else-if="previewBlobUrl"
          :src="previewBlobUrl"
          :alt="detail?.signed_file_name || '合同扫描件'"
          class="scan-preview-img"
        />
      </div>
      <template #footer>
        <el-button icon="Download" @click="downloadScan">下载原文件</el-button>
        <el-button type="primary" @click="previewDialog = false">关闭</el-button>
      </template>
    </el-dialog>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { contractApi } from "@/api/contract";
import ContractPreviewSheet from "@/components/ContractPreviewSheet.vue";
import { useLatestAsync } from "@/composables/useLatestAsync";
import {
  CONTRACT_DIRECTION_MAP,
  CONTRACT_STATUS_MAP,
  CONTRACT_TYPE_MAP,
  ORDER_STATUS_MAP,
  PURCHASE_STATUS_MAP,
} from "@/constants/enums";
import { useAuthStore } from "@/stores/auth";
import type { ContractDetail } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { formatFileSize, rethrowUnexpectedError, todayIsoDate } from "@/utils/contract";
import { formatDateTime, formatMoney } from "@/utils/format";

const props = defineProps<{
  modelValue: boolean;
  contractId: number | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", val: boolean): void;
  (e: "updated"): void;
}>();

const router = useRouter();
const authStore = useAuthStore();
const loader = useLatestAsync();

const loading = ref(false);
const acting = ref(false);
const detail = ref<ContractDetail | null>(null);
const activeTab = ref<"preview" | "linked">("preview");

const rejectDialog = ref(false);
const rejectRemark = ref("");
const signDialog = ref(false);
const signDateInput = ref("");
const signRemarkInput = ref("");
const voidDialog = ref(false);
const voidReason = ref("");

const uploadDialog = ref(false);
const fileInputRef = ref<HTMLInputElement | null>(null);
const selectedFile = ref<File | null>(null);
const uploadMarkSigned = ref(true);
const uploading = ref(false);
const downloadingScan = ref(false);
const previewDialog = ref(false);
const previewLoading = ref(false);
const previewBlobUrl = ref("");
const previewIsPdf = ref(false);

const hasWritePerm = computed(() => {
  if (!detail.value) return false;
  return detail.value.direction === "SALES"
    ? authStore.canWriteSalesContracts
    : authStore.canWritePurchaseContracts;
});

const hasApprovePerm = computed(() => {
  if (!detail.value) return false;
  return detail.value.direction === "SALES"
    ? authStore.canApproveSalesContracts
    : authStore.canApprovePurchaseContracts;
});

const canShowScanArchive = computed(() => {
  if (!detail.value) return false;
  return ["APPROVED", "SENT", "SIGNED", "EXECUTING", "COMPLETED"].includes(detail.value.status);
});

const canVoid = computed(() => {
  const d = detail.value;
  if (!d) return false;
  if (d.status === "DRAFT") return hasWritePerm.value || hasApprovePerm.value;
  if (["PENDING_REVIEW", "APPROVED", "SENT"].includes(d.status)) return hasApprovePerm.value;
  if (d.status === "SIGNED") return hasApprovePerm.value && (d.linked_order_count || 0) === 0;
  return false;
});

const isLinkableStatus = computed(() => {
  if (!detail.value) return false;
  return ["APPROVED", "SENT", "SIGNED", "EXECUTING"].includes(detail.value.status);
});

const canConvertToOrder = computed(
  () =>
    detail.value?.direction === "SALES" &&
    isLinkableStatus.value &&
    authStore.hasPerm("order:write"),
);

const canConvertToPurchase = computed(
  () =>
    detail.value?.direction === "PURCHASE" &&
    isLinkableStatus.value &&
    authStore.hasPerm("purchase:write"),
);

const linkedTabLabel = computed(() => {
  const cnt = detail.value?.linked_order_count || 0;
  return cnt > 0 ? `关联业务单据与执行进度 (${cnt})` : "关联业务单据与执行进度";
});

async function loadDetail(id: number) {
  loading.value = true;
  const { seq, signal } = loader.next();
  try {
    const res = await contractApi.get(id, { signal });
    if (!loader.isLatest(seq)) return;
    detail.value = res;
  } catch (err) {
    if (loader.isLatest(seq)) {
      emit("update:modelValue", false);
    }
    rethrowUnexpectedError(err);
  } finally {
    if (loader.isLatest(seq)) {
      loading.value = false;
    }
  }
}

watch(
  () => [props.modelValue, props.contractId] as const,
  ([open, id]) => {
    if (open && id) {
      activeTab.value = "preview";
      loadDetail(id);
    } else if (!open) {
      loader.cancel();
      revokePreviewUrl();
    }
  },
  { immediate: true },
);

function goEdit() {
  if (!detail.value) return;
  emit("update:modelValue", false);
  router.push(`/contracts/editor/${detail.value.id}`);
}

function goPrint() {
  if (!detail.value) return;
  emit("update:modelValue", false);
  router.push(`/contracts/${detail.value.id}/print`);
}

async function handleSubmit() {
  if (!detail.value) return;
  if (
    !(await confirmAction(
      "确认提交当前合同？若符合标准模板且未触发风控阈值将自动定稿，否则将送交主管轻审批。",
      "提交合同",
    ))
  ) {
    return;
  }
  acting.value = true;
  try {
    const updated = await contractApi.submit(detail.value.id);
    detail.value = updated;
    ElMessage.success(
      updated.status === "PENDING_REVIEW" ? "合同已提交审核，待主管复核" : "合同已自动定稿生效",
    );
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

async function handleApprove() {
  if (!detail.value) return;
  if (!(await confirmAction("确认审核通过并定稿该合同？", "审批通过"))) return;
  acting.value = true;
  try {
    detail.value = await contractApi.approve(detail.value.id);
    ElMessage.success("合同已审核通过并定稿");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

function openRejectDialog() {
  rejectRemark.value = "";
  rejectDialog.value = true;
}

async function confirmReject() {
  if (!detail.value) return;
  if (!rejectRemark.value.trim()) {
    ElMessage.warning("请填写驳回原因");
    return;
  }
  acting.value = true;
  try {
    detail.value = await contractApi.reject(detail.value.id, rejectRemark.value.trim());
    rejectDialog.value = false;
    ElMessage.success("合同已驳回至草稿");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

async function handleMarkSent() {
  if (!detail.value) return;
  acting.value = true;
  try {
    detail.value = await contractApi.markSent(detail.value.id);
    ElMessage.success("已标记发送对方");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

function openSignDialog() {
  signDateInput.value = detail.value?.sign_date || todayIsoDate();
  signRemarkInput.value = "";
  signDialog.value = true;
}

async function confirmMarkSigned() {
  if (!detail.value) return;
  acting.value = true;
  try {
    detail.value = await contractApi.markSigned(detail.value.id, {
      sign_date: signDateInput.value || undefined,
      remark: signRemarkInput.value.trim(),
    });
    signDialog.value = false;
    ElMessage.success("已标记双签生效");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

async function handleComplete() {
  if (!detail.value) return;
  if (!(await confirmAction("确认将该合同标记为履约完成？", "履约完成"))) return;
  acting.value = true;
  try {
    detail.value = await contractApi.complete(detail.value.id);
    ElMessage.success("合同已标记履约完成");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

function openVoidDialog() {
  voidReason.value = "";
  voidDialog.value = true;
}

async function confirmVoid() {
  if (!detail.value) return;
  if (!voidReason.value.trim()) {
    ElMessage.warning("请填写作废原因");
    return;
  }
  acting.value = true;
  try {
    detail.value = await contractApi.voidContract(detail.value.id, voidReason.value.trim());
    voidDialog.value = false;
    ElMessage.success("合同已作废");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

async function handleDuplicate() {
  if (!detail.value) return;
  acting.value = true;
  try {
    const cloned = await contractApi.duplicate(detail.value.id);
    ElMessage.success(`已复制为新草稿 ${cloned.contract_no}`);
    emit("updated");
    emit("update:modelValue", false);
    router.push(`/contracts/editor/${cloned.id}`);
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    acting.value = false;
  }
}

function openUploadDialog() {
  selectedFile.value = null;
  uploadMarkSigned.value = Boolean(
    detail.value && (detail.value.status === "APPROVED" || detail.value.status === "SENT"),
  );
  uploadDialog.value = true;
}

function triggerFilePick() {
  fileInputRef.value?.click();
}

function onFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  const lower = file.name.toLowerCase();
  const validExt = [".pdf", ".png", ".jpg", ".jpeg", ".webp"].some((ext) => lower.endsWith(ext));
  if (!validExt) {
    ElMessage.warning("仅支持 PDF、PNG、JPG、WEBP 格式的签章扫描件");
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.warning("扫描件大小不能超过 10 MB");
    return;
  }
  selectedFile.value = file;
}

async function confirmUploadScan() {
  if (!detail.value || !selectedFile.value) return;
  uploading.value = true;
  try {
    const shouldMark =
      uploadMarkSigned.value &&
      (detail.value.status === "APPROVED" || detail.value.status === "SENT");
    detail.value = await contractApi.uploadSignedFile(
      detail.value.id,
      selectedFile.value,
      shouldMark,
    );
    uploadDialog.value = false;
    ElMessage.success("双签扫描件已归档");
    emit("updated");
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    uploading.value = false;
  }
}

function revokePreviewUrl() {
  if (previewBlobUrl.value) {
    URL.revokeObjectURL(previewBlobUrl.value);
    previewBlobUrl.value = "";
  }
}

async function openScanPreview() {
  if (!detail.value) return;
  previewLoading.value = true;
  try {
    revokePreviewUrl();
    const { blob, contentType } = await contractApi.fetchSignedFileBlob(detail.value.id, false);
    const mime = contentType || detail.value.signed_file_mime || blob.type;
    previewIsPdf.value = mime.includes("pdf");
    previewBlobUrl.value = URL.createObjectURL(blob);
    previewDialog.value = true;
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    previewLoading.value = false;
  }
}

async function downloadScan() {
  if (!detail.value) return;
  downloadingScan.value = true;
  try {
    await contractApi.downloadSignedFile(
      detail.value.id,
      detail.value.signed_file_name || `${detail.value.contract_no}.pdf`,
    );
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    downloadingScan.value = false;
  }
}

function goCreateLinkedOrder() {
  if (!detail.value) return;
  emit("update:modelValue", false);
  router.push({
    path: "/orders",
    query: { action: "create", contract_id: String(detail.value.id) },
  });
}

function goCreateLinkedPurchase() {
  if (!detail.value) return;
  emit("update:modelValue", false);
  router.push({
    path: "/purchases",
    query: { action: "create", contract_id: String(detail.value.id) },
  });
}

function goOrderDetail(orderId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/orders", query: { order_id: String(orderId) } });
}

function goPurchaseDetail(purchaseId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/purchases", query: { purchase_id: String(purchaseId) } });
}

onUnmounted(() => {
  revokePreviewUrl();
});
</script>

<style scoped>
.contract-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.drawer-header-card {
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.header-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.header-identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.header-amount {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
}

.header-amount-label {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.header-amount-val {
  font-size: 18px;
  font-weight: 700;
  color: var(--xc-primary);
}

.header-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--xc-text);
  line-height: 1.4;
}

.header-meta-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  font-size: 12.5px;
  color: var(--xc-text-secondary);
}

.action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-card-bg);
}

.action-bar-left,
.action-bar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.action-bar :deep(.el-button + .el-button) {
  margin-left: 0;
}

.scan-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 12px;
  padding: 12px 14px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-card-bg);
}

.scan-card-left {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.scan-card-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.scan-file-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
  color: var(--xc-text-secondary);
}

.scan-file-name {
  font-weight: 500;
  color: var(--xc-text);
  word-break: break-all;
}

.scan-file-size,
.scan-empty-hint {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.scan-card-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.scan-card-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.sheet-stage {
  overflow-x: auto;
  padding: 16px;
  border-radius: 10px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
}

.sheet-stage :deep(.contract-a4-sheet) {
  margin: 0 auto;
}

.exec-progress-card {
  padding: 14px 16px;
  margin-bottom: 14px;
  border-radius: 10px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.exec-progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.exec-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.exec-label {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.exec-numbers {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 15px;
  color: var(--xc-text);
}

.exec-sep {
  color: var(--xc-text-muted);
}

.exec-rate {
  font-size: 13px;
  color: var(--xc-primary);
  font-weight: 600;
}

.source-doc-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-top: 6px;
  border-top: 1px solid var(--xc-border);
}

.hidden-file-input {
  display: none;
}

.upload-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.upload-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 28px 16px;
  border: 1.5px dashed var(--xc-border);
  border-radius: 10px;
  background: var(--xc-surface-muted);
  cursor: pointer;
  text-align: center;
  transition: border-color 140ms var(--xc-ease);
}

.upload-dropzone:hover {
  border-color: var(--xc-primary);
}

.upload-icon {
  color: var(--xc-primary);
}

.upload-selected {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--xc-text);
}

.upload-selected span,
.upload-placeholder {
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.upload-switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.scan-preview-wrap {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 460px;
  max-height: 74vh;
  overflow: auto;
  background: var(--xc-surface-muted);
  border-radius: 8px;
  padding: 12px;
}

.scan-preview-pdf {
  width: 100%;
  height: 70vh;
  border: none;
  border-radius: 6px;
  background: #ffffff;
}

.scan-preview-img {
  max-width: 100%;
  max-height: 70vh;
  object-fit: contain;
  border-radius: 4px;
}
</style>
