<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input
          v-model="keyword"
          placeholder="客户名称 / 信用代码 / 手机"
          clearable
          style="width: 240px"
          @keyup.enter="handleSearch"
        />
        <el-select v-model="levelFilter" placeholder="客户等级" clearable style="width: 135px" @change="handleSearch">
          <el-option label="普通客户" value="NORMAL" />
          <el-option label="VIP 客户" value="VIP" />
          <el-option label="SVIP 大客户" value="SVIP" />
        </el-select>
        <el-button type="primary" @click="handleSearch">查询</el-button>
      </div>
      <div>
        <el-button v-perm="'customer:merge'" @click="openMergeDialog">客户合并</el-button>
        <el-button v-perm="'customer:write'" type="primary" @click="openCreateCustomer">新建客户</el-button>
      </div>
    </div>

    <el-table :data="customers" v-loading="loading" stripe size="small" empty-text="暂无客户档案">
      <el-table-column prop="id" label="ID" width="70" />
      <el-table-column prop="customer_name" label="客户名称" min-width="180" show-overflow-tooltip />
      <el-table-column label="类型" width="90">
        <template #default="{ row }">{{ row.customer_type === 1 ? "工厂客户" : "个人客户" }}</template>
      </el-table-column>
      <el-table-column label="等级" width="110">
        <template #default="{ row }">
          <el-tag :type="CUSTOMER_LEVEL_MAP[row.level]?.type || 'info'" size="small">
            {{ CUSTOMER_LEVEL_MAP[row.level]?.label || row.level }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="contact_person" label="主联系人" width="100">
        <template #default="{ row }">{{ row.contact_person || "-" }}</template>
      </el-table-column>
      <el-table-column prop="phone" label="联系电话" width="125">
        <template #default="{ row }">{{ row.phone || "-" }}</template>
      </el-table-column>
      <el-table-column prop="order_count" label="成交单数" width="85" align="right" />
      <el-table-column label="操作" width="300" fixed="right">
        <template #default="{ row }">
          <el-button v-perm="'customer:write'" link type="primary" size="small" @click="openEditCustomer(row)">编辑</el-button>
          <el-button link type="primary" size="small" @click="openContacts(row)">多联系人</el-button>
          <el-button link type="primary" size="small" @click="openCrossShop(row)">跨店统计</el-button>
          <el-button v-perm="['report:read', 'finance:read', 'customer:write']" link type="success" size="small" @click="exportStatement(row.id)">对账单</el-button>
          <el-button v-perm="'customer:write'" link type="danger" size="small" @click="removeCustomer(row.id)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="page"
        :page-size="20"
        :total="total"
        layout="total, prev, pager, next"
        @current-change="loadList"
      />
    </div>

    <!-- Create / Edit Customer -->
    <el-dialog
      v-model="createDialog"
      :title="editingCustomerId ? '编辑客户档案' : '新建客户（自动防重）'"
      width="520px"
      @closed="createFormRef?.clearValidate()"
    >
      <el-form ref="createFormRef" :model="form" :rules="createRules" label-width="110px">
        <el-form-item label="客户类型">
          <el-radio-group v-model="form.customer_type" @change="createFormRef?.clearValidate()">
            <el-radio :value="1">工厂客户</el-radio>
            <el-radio :value="2">个人客户</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="客户名称" prop="customer_name">
          <el-input v-model="form.customer_name" placeholder="请输入客户名称" />
        </el-form-item>
        <el-form-item label="营业执照全称" prop="license_name">
          <el-input v-model="form.license_name" :placeholder="form.customer_type === 1 ? '请输入营业执照全称' : '选填'" />
        </el-form-item>
        <el-form-item label="统一信用代码" prop="credit_code">
          <el-input v-model="form.credit_code" :placeholder="form.customer_type === 1 ? '请输入统一信用代码' : '选填'" />
        </el-form-item>
        <el-form-item label="主联系人" prop="contact_person">
          <el-input v-model="form.contact_person" :placeholder="form.customer_type === 1 ? '请输入主联系人' : '选填'" />
        </el-form-item>
        <el-form-item label="联系电话" prop="phone">
          <el-input v-model="form.phone" :placeholder="form.customer_type === 1 ? '请输入联系电话' : '选填'" />
        </el-form-item>
        <el-form-item label="客户等级">
          <el-select v-model="form.level" style="width: 100%">
            <el-option label="普通客户" value="NORMAL" />
            <el-option label="VIP 客户" value="VIP" />
            <el-option label="SVIP 大客户" value="SVIP" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">
          {{ editingCustomerId ? "保存修改" : "建档" }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Contacts Drawer -->
    <el-drawer v-model="contactDrawer" :title="`多采购联系人 - ${activeCustomer?.customer_name || ''}`" size="540px">
      <el-form :model="contactForm" inline style="margin-bottom: 14px">
        <el-form-item><el-input v-model="contactForm.contact_name" placeholder="姓名（必填）" style="width: 115px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.contact_phone" placeholder="手机" style="width: 130px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.position" placeholder="职位" style="width: 110px" /></el-form-item>
        <el-form-item><el-button type="primary" :loading="savingContact" @click="addContact">添加</el-button></el-form-item>
      </el-form>
      <el-table :data="contacts" size="small" stripe empty-text="暂无联系人">
        <el-table-column prop="contact_name" label="姓名" width="100" />
        <el-table-column prop="contact_phone" label="电话" width="130" />
        <el-table-column prop="position" label="职位" />
        <el-table-column label="操作" width="75">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="deleteContact(row.id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- Cross-Shop Matrix Dialog -->
    <el-dialog v-model="crossShopDialog" :title="`跨店消费统计 - ${crossShopData?.customer_name || ''}`" width="640px">
      <el-table :data="crossShopData?.shops || []" size="small" stripe empty-text="暂无跨店消费记录">
        <el-table-column prop="shop_name" label="店铺名称" min-width="150" />
        <el-table-column prop="platform" label="平台" width="90" />
        <el-table-column prop="order_count" label="订单数" width="80" align="right" />
        <el-table-column label="实付总额" align="right">
          <template #default="{ row }">{{ formatMoney(row.gross_amount) }}</template>
        </el-table-column>
        <el-table-column label="净消费额" align="right">
          <template #default="{ row }">{{ formatMoney(row.net_amount) }}</template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <!-- Merge Customers Dialog -->
    <el-dialog v-model="mergeDialog" title="事务级客户合并（迁移订单/联系人/店铺关联）" width="540px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="合并后，待合并源客户的全部订单、联系人与店铺关联将迁移至主客户，且源客户将被归档停用，操作不可逆。"
      />
      <el-form :model="mergeForm" label-width="115px">
        <el-form-item label="保留主客户" required>
          <el-select
            v-model="mergeForm.target_id"
            filterable
            placeholder="搜索选择要保留的主客户"
            style="width: 100%"
            @change="onMergeTargetChange"
          >
            <el-option
              v-for="c in mergeCustomerOptions"
              :key="c.id"
              :label="`${c.customer_name} (#${c.id}${c.phone ? ` · ${c.phone}` : ''})`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="待合并源客户" required>
          <el-select
            v-model="mergeForm.source_ids"
            multiple
            filterable
            placeholder="搜索并多选要被合并掉的重复客户"
            style="width: 100%"
          >
            <el-option
              v-for="c in mergeSourceOptions"
              :key="c.id"
              :label="`${c.customer_name} (#${c.id}${c.phone ? ` · ${c.phone}` : ''})`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="mergeDialog = false">取消</el-button>
        <el-button type="danger" :loading="merging" @click="submitMerge">确认合并</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { partnerApi } from "@/api/partner";
import { reportApi } from "@/api/report";
import { useAppStore } from "@/stores/app";
import type { CompanyContact, CrossShopStat, Customer } from "@/types/api";
import { CUSTOMER_LEVEL_MAP, formatMoney } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const loading = ref(false);
const keyword = ref("");
const levelFilter = ref("");
const page = ref(1);
const total = ref(0);
const customers = ref<Customer[]>([]);

const createDialog = ref(false);
const creating = ref(false);
const editingCustomerId = ref<number | null>(null);
const createFormRef = ref<FormInstance>();
const form = reactive({
  customer_type: 1,
  customer_name: "",
  license_name: "",
  credit_code: "",
  contact_person: "",
  phone: "",
  level: "NORMAL",
});
const createRules = computed<FormRules>(() => {
  const isFactory = form.customer_type === 1;
  return {
    customer_name: [{ required: true, whitespace: true, message: "请输入客户名称", trigger: "blur" }],
    license_name: isFactory
      ? [{ required: true, whitespace: true, message: "请输入营业执照全称", trigger: "blur" }]
      : [],
    credit_code: isFactory
      ? [{ required: true, whitespace: true, message: "请输入统一信用代码", trigger: "blur" }]
      : [],
    contact_person: isFactory
      ? [{ required: true, whitespace: true, message: "请输入主联系人", trigger: "blur" }]
      : [],
    phone: isFactory
      ? [{ required: true, whitespace: true, message: "请输入联系电话", trigger: "blur" }]
      : [],
  };
});

const contactDrawer = ref(false);
const savingContact = ref(false);
const activeCustomer = ref<Customer | null>(null);
const contacts = ref<CompanyContact[]>([]);
const contactForm = reactive({ contact_name: "", contact_phone: "", position: "" });

const crossShopDialog = ref(false);
const crossShopData = ref<CrossShopStat | null>(null);

const mergeDialog = ref(false);
const merging = ref(false);
const mergeCustomerOptions = ref<Customer[]>([]);
const mergeForm = reactive({
  target_id: undefined as number | undefined,
  source_ids: [] as number[],
});
const mergeSourceOptions = computed(() =>
  mergeCustomerOptions.value.filter((c) => c.id !== mergeForm.target_id),
);

async function loadList() {
  loading.value = true;
  try {
    const res = await partnerApi.listCustomers({
      page: page.value,
      page_size: 20,
      keyword: keyword.value.trim() || undefined,
      level: levelFilter.value || undefined,
    });
    customers.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

function openCreateCustomer() {
  editingCustomerId.value = null;
  Object.assign(form, {
    customer_type: 1,
    customer_name: "",
    license_name: "",
    credit_code: "",
    contact_person: "",
    phone: "",
    level: "NORMAL",
  });
  createDialog.value = true;
}

function openEditCustomer(row: Customer) {
  editingCustomerId.value = row.id;
  Object.assign(form, {
    customer_type: row.customer_type || 1,
    customer_name: row.customer_name || "",
    license_name: row.license_name || "",
    credit_code: row.credit_code || "",
    contact_person: row.contact_person || "",
    phone: row.phone || "",
    level: row.level || "NORMAL",
  });
  createDialog.value = true;
}

async function submitCreate() {
  const valid = await createFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  creating.value = true;
  try {
    const payload = {
      ...form,
      customer_name: form.customer_name.trim(),
      license_name: form.license_name.trim(),
      credit_code: form.credit_code.trim(),
      contact_person: form.contact_person.trim(),
      phone: form.phone.trim(),
    };
    if (editingCustomerId.value) {
      await partnerApi.updateCustomer(editingCustomerId.value, payload);
      ElMessage.success("客户档案已更新");
    } else {
      await partnerApi.createCustomer(payload);
      ElMessage.success("客户建档成功");
    }
    createDialog.value = false;
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    creating.value = false;
  }
}

async function removeCustomer(id: number) {
  if (!(await confirmAction("确认删除该客户档案？", "删除客户"))) return;
  try {
    await partnerApi.deleteCustomer(id);
    ElMessage.success("已删除");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openContacts(row: Customer) {
  activeCustomer.value = row;
  Object.assign(contactForm, { contact_name: "", contact_phone: "", position: "" });
  contactDrawer.value = true;
  contacts.value = await partnerApi.listCustomerContacts(row.id);
}

async function addContact() {
  if (!activeCustomer.value) return;
  if (!contactForm.contact_name.trim()) {
    ElMessage.warning("请填写联系人姓名");
    return;
  }
  savingContact.value = true;
  try {
    await partnerApi.addCustomerContact(activeCustomer.value.id, {
      contact_name: contactForm.contact_name.trim(),
      contact_phone: contactForm.contact_phone.trim(),
      position: contactForm.position.trim(),
    });
    Object.assign(contactForm, { contact_name: "", contact_phone: "", position: "" });
    contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
    ElMessage.success("联系人已添加");
  } finally {
    savingContact.value = false;
  }
}

async function deleteContact(contactId: number) {
  if (!(await confirmAction("确认删除该联系人？", "删除联系人"))) return;
  await partnerApi.deleteContact(contactId);
  ElMessage.success("联系人已删除");
  if (activeCustomer.value) contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
}

async function openCrossShop(row: Customer) {
  crossShopData.value = await partnerApi.getCrossShopStats(row.id);
  crossShopDialog.value = true;
}

async function exportStatement(customerId: number) {
  await reportApi.exportCustomerStatement(customerId);
}

async function openMergeDialog() {
  try {
    const res = await partnerApi.listCustomers({ page: 1, page_size: 100 });
    mergeCustomerOptions.value = res.items;
  } catch {
    mergeCustomerOptions.value = customers.value;
  }
  mergeForm.target_id = undefined;
  mergeForm.source_ids = [];
  mergeDialog.value = true;
}

function onMergeTargetChange(targetId: number) {
  mergeForm.source_ids = mergeForm.source_ids.filter((id) => id !== targetId);
}

async function submitMerge() {
  if (!mergeForm.target_id) {
    ElMessage.warning("请选择保留的主客户");
    return;
  }
  if (!mergeForm.source_ids.length) {
    ElMessage.warning("请至少选择一个待合并的源客户");
    return;
  }
  const targetName =
    mergeCustomerOptions.value.find((c) => c.id === mergeForm.target_id)?.customer_name ||
    `#${mergeForm.target_id}`;
  const sourceNames = mergeForm.source_ids
    .map(
      (id) =>
        mergeCustomerOptions.value.find((c) => c.id === id)?.customer_name || `#${id}`,
    )
    .join("、");
  if (
    !(await confirmAction(
      `确认将【${sourceNames}】合并至主客户【${targetName}】？此操作不可逆！`,
      "确认合并客户",
    ))
  ) {
    return;
  }
  merging.value = true;
  try {
    await partnerApi.mergeCustomers(mergeForm.source_ids, mergeForm.target_id);
    mergeDialog.value = false;
    ElMessage.success("客户合并完成");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } finally {
    merging.value = false;
  }
}

onMounted(loadList);
</script>
