<template>
  <div class="contract-print-page">
    <header class="print-toolbar no-print">
      <div class="print-toolbar-left">
        <el-button icon="ArrowLeft" @click="goBack">返回</el-button>
        <div v-if="detail" class="print-doc-meta">
          <span class="mono print-doc-no">{{ detail.contract_no }}</span>
          <span class="print-doc-title">{{ detail.title }}</span>
          <el-tag
            :type="CONTRACT_STATUS_MAP[detail.status]?.type || 'info'"
            size="small"
          >
            {{ CONTRACT_STATUS_MAP[detail.status]?.label || detail.status }}
          </el-tag>
        </div>
      </div>

      <div class="print-toolbar-actions">
        <el-button
          v-if="detail?.has_signed_file"
          icon="Download"
          :loading="downloading"
          @click="downloadSignedScan"
        >
          下载签章扫描件
        </el-button>
        <el-button
          type="primary"
          icon="Printer"
          :disabled="!detail"
          @click="triggerPrint"
        >
          打印 / 另存 PDF
        </el-button>
      </div>
    </header>

    <main v-loading="loading" class="print-stage">
      <div v-if="errorMsg" class="print-error-card no-print">
        <el-result icon="warning" title="无法加载合同" :sub-title="errorMsg">
          <template #extra>
            <el-button type="primary" @click="goBack">返回合同列表</el-button>
          </template>
        </el-result>
      </div>
      <div v-else-if="detail" class="print-sheet-wrapper">
        <ContractPreviewSheet :sheet="detail" :for-print="true" />
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { contractApi } from "@/api/contract";
import ContractPreviewSheet from "@/components/ContractPreviewSheet.vue";
import { CONTRACT_STATUS_MAP } from "@/constants/enums";
import type { ContractDetail } from "@/types/api";
import { rethrowUnexpectedError } from "@/utils/contract";

const route = useRoute();
const router = useRouter();

const loading = ref(false);
const downloading = ref(false);
const detail = ref<ContractDetail | null>(null);
const errorMsg = ref("");

async function loadContract() {
  const id = Number(route.params.id);
  if (!Number.isFinite(id) || id <= 0) {
    errorMsg.value = "合同编号参数无效";
    return;
  }
  loading.value = true;
  errorMsg.value = "";
  try {
    const res = await contractApi.get(id);
    detail.value = res;
    document.title = `${res.contract_no} - ${res.title}`;
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "合同不存在或无访问权限";
  } finally {
    loading.value = false;
  }
}

function triggerPrint() {
  window.print();
}

async function downloadSignedScan() {
  if (!detail.value) return;
  downloading.value = true;
  try {
    await contractApi.downloadSignedFile(
      detail.value.id,
      detail.value.signed_file_name || `${detail.value.contract_no}.pdf`,
    );
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    downloading.value = false;
  }
}

function goBack() {
  if (window.history.length > 1) {
    router.back();
  } else {
    router.push({
      path: "/contracts",
      query: detail.value ? { contract_id: String(detail.value.id) } : undefined,
    });
  }
}

onMounted(() => {
  loadContract();
});
</script>

<style scoped>
.contract-print-page {
  min-height: 100vh;
  background: var(--xc-surface-muted);
  display: flex;
  flex-direction: column;
}

.print-toolbar {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
}

.print-toolbar-left,
.print-toolbar-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.print-toolbar-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.print-doc-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.print-doc-no {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.print-doc-title {
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.print-stage {
  flex: 1;
  padding: 24px 16px 40px;
  overflow-x: auto;
}

.print-sheet-wrapper {
  width: fit-content;
  margin: 0 auto;
}

.print-error-card {
  max-width: 520px;
  margin: 40px auto;
  padding: 20px;
  border-radius: var(--xc-card-radius);
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
}

@page {
  size: A4 portrait;
  margin: 12mm;
}

@media print {
  .no-print {
    display: none !important;
  }

  .contract-print-page {
    background: #ffffff !important;
    min-height: auto !important;
  }

  .print-stage {
    padding: 0 !important;
    overflow: visible !important;
  }

  .print-sheet-wrapper {
    width: auto !important;
    margin: 0 !important;
  }
}
</style>
