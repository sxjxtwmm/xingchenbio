<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <el-tab-pane label="供应商档案" name="suppliers">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              placeholder="供应商名称 / 信用代码"
              clearable
              style="width: 240px"
              @keyup.enter="loadSuppliers"
            />
            <el-select
              v-model="taxpayerFilter"
              placeholder="纳税人资质"
              clearable
              style="width: 140px"
              @change="loadSuppliers"
            >
              <el-option label="一般纳税人" value="GENERAL" />
              <el-option label="小规模" value="SMALL_SCALE" />
            </el-select>
            <el-button type="primary" @click="loadSuppliers">查询</el-button>
          </div>
          <el-button type="primary" @click="openCreateSupplier">新增供应商</el-button>
        </div>

        <el-table :data="suppliers" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="supplier_name" label="供应商全称" min-width="200" />
          <el-table-column label="纳税人资质" width="120">
            <template #default="{ row }">
              <el-tag
                v-if="row.taxpayer_type === 'GENERAL'"
                type="primary"
                size="small"
              >
                一般纳税人
              </el-tag>
              <el-tag
                v-else-if="row.taxpayer_type === 'SMALL_SCALE'"
                type="warning"
                size="small"
              >
                小规模
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="contact_person" label="联系人" width="100" />
          <el-table-column prop="contact_phone" label="联系电话" width="130" />
          <el-table-column prop="bank_name" label="开户行" width="150" show-overflow-tooltip />
          <el-table-column prop="credit_code" label="信用代码" width="160" class-name="mono" />
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEditSupplier(row)">编辑</el-button>
              <el-button link type="danger" size="small" @click="removeSupplier(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="供应商报价台账" name="quotes">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-checkbox v-model="activeOnly" @change="loadQuotes">仅看当前有效报价</el-checkbox>
          </div>
          <el-button type="primary" @click="quoteDialog = true">登记报价</el-button>
        </div>

        <el-table :data="quotes" stripe size="small">
          <el-table-column prop="quote_no" label="报价单号" width="155" class-name="mono" />
          <el-table-column label="供应商" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
          </el-table-column>
          <el-table-column prop="sku_id" label="SKU ID" width="90" />
          <el-table-column label="报价单价" width="110" align="right">
            <template #default="{ row }">{{ formatMoney(row.quote_price) }}</template>
          </el-table-column>
          <el-table-column label="含税" width="75">
            <template #default="{ row }">{{ row.is_tax_included === 1 ? "含税" : "不含" }}</template>
          </el-table-column>
          <el-table-column prop="min_order_qty" label="MOQ" width="85" align="right" />
          <el-table-column prop="valid_start_date" label="生效日" width="110" />
          <el-table-column prop="valid_end_date" label="截止日" width="110">
            <template #default="{ row }">{{ row.valid_end_date || "长期有效" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "有效" : "作废" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="85">
            <template #default="{ row }">
              <el-button v-if="row.status === 1" link type="danger" size="small" @click="voidQuote(row.id)">作废</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="supDialog" :title="editingSupplierId ? '编辑供应商' : '新增供应商'" width="520px">
      <el-form :model="supForm" label-width="110px">
        <el-form-item label="供应商全称" required><el-input v-model="supForm.supplier_name" /></el-form-item>
        <el-form-item label="纳税人资质" required>
          <el-radio-group v-model="supForm.taxpayer_type">
            <el-radio value="GENERAL">一般纳税人</el-radio>
            <el-radio value="SMALL_SCALE">小规模</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="联系人"><el-input v-model="supForm.contact_person" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="supForm.contact_phone" /></el-form-item>
        <el-form-item label="开户银行"><el-input v-model="supForm.bank_name" /></el-form-item>
        <el-form-item label="对公账号"><el-input v-model="supForm.bank_account" /></el-form-item>
        <el-form-item label="联行号"><el-input v-model="supForm.bank_cnaps" /></el-form-item>
        <el-form-item label="统一信用代码"><el-input v-model="supForm.credit_code" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="supDialog = false">取消</el-button>
        <el-button type="primary" @click="submitSupplier">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="quoteDialog" title="登记供应商报价" width="480px">
      <el-form :model="quoteForm" label-width="100px">
        <el-form-item label="供应商" required>
          <el-select v-model="quoteForm.supplier_id" style="width: 100%">
            <el-option v-for="s in suppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="SKU ID" required><el-input-number v-model="quoteForm.sku_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="报价单价" required><el-input-number v-model="quoteForm.quote_price" :min="0.01" :precision="4" style="width: 100%" /></el-form-item>
        <el-form-item label="最小起订量"><el-input-number v-model="quoteForm.min_order_qty" :min="0.01" style="width: 100%" /></el-form-item>
        <el-form-item label="是否含税">
          <el-radio-group v-model="quoteForm.is_tax_included">
            <el-radio :value="1">含税</el-radio>
            <el-radio :value="0">不含税</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="quoteForm.remark" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="quoteDialog = false">取消</el-button>
        <el-button type="primary" @click="submitQuote">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { partnerApi } from "@/api/partner";
import { useAppStore } from "@/stores/app";
import type { Supplier, SupplierQuote, TaxpayerType } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const activeTab = ref("suppliers");
const keyword = ref("");
const taxpayerFilter = ref<TaxpayerType | "">("");
const activeOnly = ref(false);

const suppliers = ref<Supplier[]>([]);
const quotes = ref<SupplierQuote[]>([]);

const supDialog = ref(false);
const editingSupplierId = ref<number | null>(null);
const quoteDialog = ref(false);

const supForm = reactive({
  supplier_name: "",
  taxpayer_type: "GENERAL" as TaxpayerType,
  contact_person: "",
  contact_phone: "",
  bank_name: "",
  bank_account: "",
  bank_cnaps: "",
  credit_code: "",
});
const quoteForm = reactive({
  supplier_id: undefined as number | undefined,
  sku_id: 1,
  quote_price: 100,
  min_order_qty: 1,
  is_tax_included: 1,
  remark: "",
});

async function loadSuppliers() {
  const res = await partnerApi.listSuppliers({
    page_size: 100,
    keyword: keyword.value || undefined,
    taxpayer_type: taxpayerFilter.value || undefined,
  });
  suppliers.value = res.items;
}

async function loadQuotes() {
  const res = await partnerApi.listQuotes({ page_size: 100, active_only: activeOnly.value });
  quotes.value = res.items;
}

function openCreateSupplier() {
  editingSupplierId.value = null;
  Object.assign(supForm, {
    supplier_name: "",
    taxpayer_type: "GENERAL" as TaxpayerType,
    contact_person: "",
    contact_phone: "",
    bank_name: "",
    bank_account: "",
    bank_cnaps: "",
    credit_code: "",
  });
  supDialog.value = true;
}

function openEditSupplier(row: Supplier) {
  editingSupplierId.value = row.id;
  Object.assign(supForm, {
    supplier_name: row.supplier_name || "",
    taxpayer_type: (row.taxpayer_type === "SMALL_SCALE" ? "SMALL_SCALE" : "GENERAL") as TaxpayerType,
    contact_person: row.contact_person || "",
    contact_phone: row.contact_phone || "",
    bank_name: row.bank_name || "",
    bank_account: row.bank_account || "",
    bank_cnaps: row.bank_cnaps || "",
    credit_code: row.credit_code || "",
  });
  supDialog.value = true;
}

async function submitSupplier() {
  if (!supForm.supplier_name.trim()) {
    ElMessage.warning("请填写供应商全称");
    return;
  }
  if (editingSupplierId.value) {
    await partnerApi.updateSupplier(editingSupplierId.value, supForm);
    ElMessage.success("供应商已更新");
  } else {
    await partnerApi.createSupplier(supForm);
    ElMessage.success("供应商已创建");
  }
  supDialog.value = false;
  await loadSuppliers();
  appStore.loadBaseOptions().catch(() => {});
}

async function removeSupplier(id: number) {
  if (!(await confirmAction("确认删除该供应商？", "删除供应商"))) return;
  await partnerApi.deleteSupplier(id);
  ElMessage.success("已删除");
  await loadSuppliers();
  appStore.loadBaseOptions().catch(() => {});
}

async function submitQuote() {
  await partnerApi.createQuote(quoteForm);
  quoteDialog.value = false;
  ElMessage.success("报价已登记");
  await loadQuotes();
}

async function voidQuote(id: number) {
  if (!(await confirmAction("确认作废该供应商报价？", "作废报价"))) return;
  await partnerApi.voidQuote(id);
  ElMessage.success("报价已作废");
  await loadQuotes();
}

onMounted(() => {
  loadSuppliers();
  loadQuotes();
});
</script>
