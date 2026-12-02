<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input
          v-model="keyword"
          placeholder="客户名称 / 信用代码 / 手机"
          clearable
          style="width: 240px"
          @keyup.enter="loadList"
        />
        <el-select v-model="levelFilter" placeholder="客户等级" clearable style="width: 120px" @change="loadList">
          <el-option label="NORMAL" value="NORMAL" />
          <el-option label="VIP" value="VIP" />
          <el-option label="SVIP" value="SVIP" />
        </el-select>
        <el-button type="primary" @click="loadList">查询</el-button>
      </div>
      <div>
        <el-button @click="mergeDialog = true">客户合并</el-button>
        <el-button type="primary" @click="createDialog = true">新建客户</el-button>
      </div>
    </div>

    <el-table :data="customers" v-loading="loading" stripe size="small">
      <el-table-column prop="id" label="ID" width="70" />
      <el-table-column prop="customer_name" label="客户名称" min-width="180" />
      <el-table-column label="类型" width="90">
        <template #default="{ row }">{{ row.customer_type === 1 ? "工厂客户" : "个人客户" }}</template>
      </el-table-column>
      <el-table-column prop="level" label="等级" width="85">
        <template #default="{ row }">
          <el-tag :type="row.level === 'SVIP' ? 'danger' : row.level === 'VIP' ? 'warning' : 'info'" size="small">
            {{ row.level }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="contact_person" label="主联系人" width="100" />
      <el-table-column prop="phone" label="联系电话" width="125" />
      <el-table-column prop="order_count" label="成交单数" width="85" align="right" />
      <el-table-column label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openContacts(row)">多联系人</el-button>
          <el-button link type="primary" size="small" @click="openCrossShop(row)">跨店统计</el-button>
          <el-button link type="success" size="small" @click="exportStatement(row.id)">对账单</el-button>
          <el-button link type="danger" size="small" @click="removeCustomer(row.id)">删除</el-button>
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

    <!-- Create Customer -->
    <el-dialog v-model="createDialog" title="新建客户（自动防重）" width="520px" @closed="createFormRef?.clearValidate()">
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
            <el-option label="NORMAL" value="NORMAL" />
            <el-option label="VIP" value="VIP" />
            <el-option label="SVIP" value="SVIP" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">建档</el-button>
      </template>
    </el-dialog>

    <!-- Contacts Drawer -->
    <el-drawer v-model="contactDrawer" :title="`多采购联系人 - ${activeCustomer?.customer_name || ''}`" size="540px">
      <el-form :model="contactForm" inline style="margin-bottom: 14px">
        <el-form-item><el-input v-model="contactForm.contact_name" placeholder="姓名" style="width: 110px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.contact_phone" placeholder="手机" style="width: 130px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.position" placeholder="职位" style="width: 110px" /></el-form-item>
        <el-form-item><el-button type="primary" @click="addContact">添加</el-button></el-form-item>
      </el-form>
      <el-table :data="contacts" size="small" stripe>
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
      <el-table :data="crossShopData?.shops || []" size="small" stripe>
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
    <el-dialog v-model="mergeDialog" title="事务级客户合并（迁移订单/联系人/店铺关联）" width="460px">
      <el-form :model="mergeForm" label-width="110px">
        <el-form-item label="目标主客户ID" required>
          <el-input-number v-model="mergeForm.target_id" :min="1" style="width: 100%" />
        </el-form-item>
        <el-form-item label="待合并源ID列表" required>
          <el-input v-model="mergeForm.source_ids_text" placeholder="多个用英文逗号隔开，如 12,15" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="mergeDialog = false">取消</el-button>
        <el-button type="danger" @click="submitMerge">确认合并</el-button>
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
import { formatMoney } from "@/utils/format";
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
const activeCustomer = ref<Customer | null>(null);
const contacts = ref<CompanyContact[]>([]);
const contactForm = reactive({ contact_name: "", contact_phone: "", position: "" });

const crossShopDialog = ref(false);
const crossShopData = ref<CrossShopStat | null>(null);

const mergeDialog = ref(false);
const mergeForm = reactive({ target_id: 1, source_ids_text: "" });

async function loadList() {
  loading.value = true;
  try {
    const res = await partnerApi.listCustomers({
      page: page.value,
      page_size: 20,
      keyword: keyword.value || undefined,
      level: levelFilter.value || undefined,
    });
    customers.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

async function submitCreate() {
  const valid = await createFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  creating.value = true;
  try {
    await partnerApi.createCustomer(form);
    createDialog.value = false;
    Object.assign(form, {
      customer_type: 1,
      customer_name: "",
      license_name: "",
      credit_code: "",
      contact_person: "",
      phone: "",
      level: "NORMAL",
    });
    ElMessage.success("客户建档成功");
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
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openContacts(row: Customer) {
  activeCustomer.value = row;
  contactDrawer.value = true;
  contacts.value = await partnerApi.listCustomerContacts(row.id);
}

async function addContact() {
  if (!activeCustomer.value || !contactForm.contact_name) return;
  await partnerApi.addCustomerContact(activeCustomer.value.id, contactForm);
  Object.assign(contactForm, { contact_name: "", contact_phone: "", position: "" });
  contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
  ElMessage.success("联系人已添加");
}

async function deleteContact(contactId: number) {
  await partnerApi.deleteContact(contactId);
  if (activeCustomer.value) contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
}

async function openCrossShop(row: Customer) {
  crossShopData.value = await partnerApi.getCrossShopStats(row.id);
  crossShopDialog.value = true;
}

async function exportStatement(customerId: number) {
  await reportApi.exportCustomerStatement(customerId);
}

async function submitMerge() {
  const ids = mergeForm.source_ids_text
    .split(",")
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isInteger(n) && n > 0);
  if (!ids.length) {
    ElMessage.warning("请输入有效的源客户ID");
    return;
  }
  if (!(await confirmAction(`确认将客户 [${ids.join(", ")}] 合并至主客户 #${mergeForm.target_id}？此操作不可逆！`, "确认合并客户"))) {
    return;
  }
  await partnerApi.mergeCustomers(ids, mergeForm.target_id);
  mergeDialog.value = false;
  ElMessage.success("客户合并完成");
  await loadList();
}

onMounted(loadList);
</script>
