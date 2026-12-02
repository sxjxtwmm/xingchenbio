<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Shops -->
      <el-tab-pane label="销售店铺" name="shops">
        <div class="page-toolbar">
          <el-button type="primary" @click="shopDialog = true">新增店铺</el-button>
        </div>
        <el-table :data="shops" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="shop_name" label="店铺名称" min-width="180" />
          <el-table-column prop="platform" label="渠道平台" width="120">
            <template #default="{ row }"><el-tag size="small">{{ row.platform }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="shop_url" label="店铺链接" min-width="200" show-overflow-tooltip />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="danger" size="small" @click="removeShop(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Warehouses -->
      <el-tab-pane label="仓库管理" name="warehouses">
        <div class="page-toolbar">
          <el-button type="primary" @click="whDialog = true">新增仓库</el-button>
        </div>
        <el-table :data="warehouses" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="warehouse_code" label="仓库编码" width="120" class-name="mono" />
          <el-table-column prop="warehouse_name" label="仓库名称" min-width="160" />
          <el-table-column prop="contact" label="联系人" width="110" />
          <el-table-column prop="phone" label="电话" width="130" />
          <el-table-column prop="address" label="地址" min-width="180" show-overflow-tooltip />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="danger" size="small" @click="removeWh(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Employees -->
      <el-tab-pane label="员工档案" name="employees">
        <div class="page-toolbar">
          <el-button type="primary" @click="openCreateEmp">新增员工</el-button>
        </div>
        <el-table :data="employees" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="name" label="姓名" min-width="110" />
          <el-table-column label="性别" width="75">
            <template #default="{ row }">{{ row.gender || "-" }}</template>
          </el-table-column>
          <el-table-column prop="id_card" label="身份证号" min-width="175" class-name="mono">
            <template #default="{ row }">{{ row.id_card || "-" }}</template>
          </el-table-column>
          <el-table-column prop="phone" label="手机号" width="135">
            <template #default="{ row }">{{ row.phone || "-" }}</template>
          </el-table-column>
          <el-table-column prop="address" label="住址" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ row.address || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "在职" : "离职" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEditEmp(row)">编辑</el-button>
              <el-button
                v-if="authStore.user?.is_super_admin && row.status === 1"
                link
                type="warning"
                size="small"
                @click="setEmpStatus(row, 0)"
              >
                设为离职
              </el-button>
              <el-button
                v-else-if="authStore.user?.is_super_admin && row.status === 0"
                link
                type="success"
                size="small"
                @click="setEmpStatus(row, 1)"
              >
                恢复在职
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Shop Charges -->
      <el-tab-pane label="店铺负责接管" name="charges">
        <div class="page-toolbar">
          <el-button type="primary" @click="chargeDialog = true">指派店铺负责人</el-button>
        </div>
        <el-table :data="charges" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="店铺名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.shopName(row.shop_id) }}</template>
          </el-table-column>
          <el-table-column label="负责员工" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.employee_id) }}</template>
          </el-table-column>
          <el-table-column prop="start_date" label="接管开始日" width="130" />
          <el-table-column prop="end_date" label="接管结束日" width="130" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_valid === 1 ? 'success' : 'info'" size="small">
                {{ row.is_valid === 1 ? "有效" : "已失效" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110">
            <template #default="{ row }">
              <el-button v-if="row.is_valid === 1" link type="warning" size="small" @click="deactivateCharge(row.id)">
                失效停用
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- System Dicts -->
      <el-tab-pane label="系统字典" name="dicts">
        <div class="page-toolbar">
          <el-button type="primary" @click="dictDialog = true">新增租户字典</el-button>
        </div>
        <el-table :data="dicts" stripe size="small">
          <el-table-column label="作用域" width="90">
            <template #default="{ row }">
              <el-tag :type="row.company_id === 0 ? 'info' : 'primary'" size="small">
                {{ row.company_id === 0 ? "全局" : "租户" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="dict_type" label="字典类型" width="150" class-name="mono" />
          <el-table-column prop="dict_code" label="字典编码" width="140" class-name="mono" />
          <el-table-column prop="dict_label" label="显示名称" min-width="160" />
          <el-table-column prop="sort" label="排序" width="80" />
        </el-table>
      </el-tab-pane>

      <!-- Company Profile -->
      <el-tab-pane label="企业信息" name="company">
        <el-form v-if="companyForm" :model="companyForm" label-width="120px" style="max-width: 560px">
          <el-form-item label="企业编码">
            <el-input :model-value="companyForm.company_code || ''" disabled />
          </el-form-item>
          <el-form-item label="营业执照全称">
            <el-input v-model="companyForm.company_name" />
          </el-form-item>
          <el-form-item label="企业简称">
            <el-input v-model="companyForm.short_name" />
          </el-form-item>
          <el-form-item label="统一信用代码">
            <el-input v-model="companyForm.tax_no" />
          </el-form-item>
          <el-form-item label="联系人">
            <el-input v-model="companyForm.contact_person" />
          </el-form-item>
          <el-form-item label="联系电话">
            <el-input v-model="companyForm.contact_phone" />
          </el-form-item>
          <el-form-item label="注册地址">
            <el-input v-model="companyForm.address" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="saveCompany">保存企业信息</el-button>
          </el-form-item>
        </el-form>
      </el-tab-pane>
    </el-tabs>

    <!-- Dialogs -->
    <el-dialog v-model="shopDialog" title="新增店铺" width="440px">
      <el-form :model="shopForm" label-width="90px">
        <el-form-item label="店铺名称" required><el-input v-model="shopForm.shop_name" /></el-form-item>
        <el-form-item label="所属平台" required>
          <el-select v-model="shopForm.platform" style="width: 100%">
            <el-option label="1688" value="1688" />
            <el-option label="天猫 (TMALL)" value="TMALL" />
            <el-option label="抖音 (DOUYIN)" value="DOUYIN" />
            <el-option label="线下大客户 (OFFLINE)" value="OFFLINE" />
          </el-select>
        </el-form-item>
        <el-form-item label="店铺链接"><el-input v-model="shopForm.shop_url" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="shopDialog = false">取消</el-button>
        <el-button type="primary" @click="submitShop">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="whDialog" title="新增仓库" width="460px">
      <el-form :model="whForm" label-width="90px">
        <el-form-item label="仓库编码" required><el-input v-model="whForm.warehouse_code" placeholder="如 WH01" /></el-form-item>
        <el-form-item label="仓库名称" required><el-input v-model="whForm.warehouse_name" /></el-form-item>
        <el-form-item label="联系人"><el-input v-model="whForm.contact" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="whForm.phone" /></el-form-item>
        <el-form-item label="仓库地址"><el-input v-model="whForm.address" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="whDialog = false">取消</el-button>
        <el-button type="primary" @click="submitWh">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="empDialog"
      :title="editingEmpId ? '编辑员工（仅可修改手机号与住址）' : '新增员工'"
      width="480px"
      @closed="empFormRef?.clearValidate()"
    >
      <el-form ref="empFormRef" :model="empForm" :rules="empRules" label-width="85px">
        <el-form-item label="姓名" prop="name">
          <el-input v-model="empForm.name" :disabled="Boolean(editingEmpId)" placeholder="请输入姓名" />
        </el-form-item>
        <el-form-item label="性别" prop="gender">
          <el-radio-group v-model="empForm.gender" :disabled="Boolean(editingEmpId)">
            <el-radio value="男">男</el-radio>
            <el-radio value="女">女</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="身份证号" prop="id_card">
          <el-input
            v-model="empForm.id_card"
            :disabled="Boolean(editingEmpId)"
            maxlength="18"
            placeholder="请输入18位身份证号"
          />
        </el-form-item>
        <el-form-item label="手机号" prop="phone">
          <el-input v-model="empForm.phone" maxlength="11" placeholder="请输入11位手机号" />
        </el-form-item>
        <el-form-item label="住址" prop="address">
          <el-input v-model="empForm.address" placeholder="请输入住址" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="empDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEmp" @click="submitEmp">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="chargeDialog" title="指派店铺负责人" width="440px">
      <el-form :model="chargeForm" label-width="90px">
        <el-form-item label="店铺" required>
          <el-select v-model="chargeForm.shop_id" style="width: 100%">
            <el-option v-for="s in shops" :key="s.id" :label="`${s.shop_name} (${s.platform})`" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责员工" required>
          <el-select v-model="chargeForm.employee_id" placeholder="仅可选择在职员工" style="width: 100%">
            <el-option v-for="e in activeEmployees" :key="e.id" :label="e.name" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="生效开始日">
          <el-date-picker v-model="chargeForm.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="chargeDialog = false">取消</el-button>
        <el-button type="primary" @click="submitCharge">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="dictDialog" title="新增字典项" width="440px">
      <el-form :model="dictForm" label-width="90px">
        <el-form-item label="字典类型" required><el-input v-model="dictForm.dict_type" placeholder="如 customer_level" /></el-form-item>
        <el-form-item label="字典编码" required><el-input v-model="dictForm.dict_code" /></el-form-item>
        <el-form-item label="显示名称" required><el-input v-model="dictForm.dict_label" /></el-form-item>
        <el-form-item label="排序号"><el-input-number v-model="dictForm.sort" :min="0" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dictDialog = false">取消</el-button>
        <el-button type="primary" @click="submitDict">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orgApi } from "@/api/org";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { Company, Employee, EmployeeShopCharge, Shop, SysDict, Warehouse } from "@/types/api";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const authStore = useAuthStore();
const activeTab = ref("shops");

const shops = ref<Shop[]>([]);
const warehouses = ref<Warehouse[]>([]);
const employees = ref<Employee[]>([]);
const activeEmployees = computed(() => employees.value.filter((e) => e.status === 1));
const charges = ref<EmployeeShopCharge[]>([]);
const dicts = ref<SysDict[]>([]);
const companyForm = ref<Company | null>(null);

const shopDialog = ref(false);
const whDialog = ref(false);
const empDialog = ref(false);
const editingEmpId = ref<number | null>(null);
const savingEmp = ref(false);
const empFormRef = ref<FormInstance>();
const empRules: FormRules = {
  name: [{ required: true, whitespace: true, message: "请输入姓名", trigger: "blur" }],
  gender: [{ required: true, message: "请选择性别", trigger: "change" }],
  id_card: [
    { required: true, whitespace: true, message: "请输入身份证号", trigger: "blur" },
    {
      pattern: /^\d{17}[\dXx]$/,
      message: "身份证号必须为18位（前17位为数字，末位可为数字或X）",
      trigger: "blur",
    },
  ],
  phone: [
    { required: true, whitespace: true, message: "请输入手机号", trigger: "blur" },
    {
      pattern: /^1[3-9]\d{9}$/,
      message: "手机号必须为11位有效手机号码",
      trigger: "blur",
    },
  ],
  address: [{ required: true, whitespace: true, message: "请输入住址", trigger: "blur" }],
};
const chargeDialog = ref(false);
const dictDialog = ref(false);

const shopForm = reactive({ shop_name: "", platform: "1688" as Shop["platform"], shop_url: "" });
const whForm = reactive({ warehouse_code: "", warehouse_name: "", contact: "", phone: "", address: "" });
const empForm = reactive({
  name: "",
  gender: "男" as "男" | "女" | "",
  id_card: "",
  phone: "",
  address: "",
});
const chargeForm = reactive<{ shop_id?: number; employee_id?: number; start_date?: string }>({});
const dictForm = reactive({ dict_type: "", dict_code: "", dict_label: "", sort: 0 });

async function loadAll() {
  const [s, w, e, c, d, co] = await Promise.all([
    orgApi.listShops(),
    orgApi.listWarehouses(),
    orgApi.listEmployees(),
    orgApi.listShopCharges(),
    orgApi.listDicts(),
    orgApi.getCompany(),
  ]);
  shops.value = s;
  warehouses.value = w;
  employees.value = e;
  charges.value = c;
  dicts.value = d;
  companyForm.value = co;
  appStore.shops = s;
  appStore.warehouses = w;
  appStore.employees = e;
}

async function submitShop() {
  await orgApi.createShop(shopForm);
  shopDialog.value = false;
  Object.assign(shopForm, { shop_name: "", platform: "1688", shop_url: "" });
  ElMessage.success("店铺已创建");
  await loadAll();
}
async function removeShop(id: number) {
  if (!(await confirmAction("确认删除该店铺？", "删除店铺"))) return;
  await orgApi.deleteShop(id);
  ElMessage.success("已删除");
  await loadAll();
}
async function submitWh() {
  await orgApi.createWarehouse(whForm);
  whDialog.value = false;
  Object.assign(whForm, { warehouse_code: "", warehouse_name: "", contact: "", phone: "", address: "" });
  ElMessage.success("仓库已创建");
  await loadAll();
}
async function removeWh(id: number) {
  if (!(await confirmAction("确认删除该仓库？", "删除仓库"))) return;
  await orgApi.deleteWarehouse(id);
  ElMessage.success("已删除");
  await loadAll();
}
function openCreateEmp() {
  editingEmpId.value = null;
  Object.assign(empForm, { name: "", gender: "男", id_card: "", phone: "", address: "" });
  empDialog.value = true;
}

function openEditEmp(row: Employee) {
  editingEmpId.value = row.id;
  Object.assign(empForm, {
    name: row.name || "",
    gender: row.gender || "",
    id_card: row.id_card || "",
    phone: row.phone || "",
    address: row.address || "",
  });
  empDialog.value = true;
}

async function submitEmp() {
  const valid = editingEmpId.value
    ? await empFormRef.value
        ?.validateField(["phone", "address"])
        .then(() => true)
        .catch(() => false)
    : await empFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingEmp.value = true;
  try {
    if (editingEmpId.value) {
      await orgApi.updateEmployee(editingEmpId.value, {
        phone: empForm.phone.trim(),
        address: empForm.address.trim(),
      });
      ElMessage.success("员工联系方式与住址已更新");
    } else {
      await orgApi.createEmployee({
        name: empForm.name.trim(),
        gender: empForm.gender,
        id_card: empForm.id_card.trim().toUpperCase(),
        phone: empForm.phone.trim(),
        address: empForm.address.trim(),
      });
      ElMessage.success("员工已创建");
    }
    empDialog.value = false;
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingEmp.value = false;
  }
}

async function setEmpStatus(row: Employee, status: 0 | 1) {
  const actionLabel = status === 0 ? "设为离职" : "恢复在职";
  if (!(await confirmAction(`确认将员工「${row.name}」${actionLabel}？`, actionLabel))) return;
  try {
    await orgApi.updateEmployeeStatus(row.id, status);
    ElMessage.success(status === 0 ? "员工已设为离职" : "员工已恢复在职");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}
async function submitCharge() {
  if (!chargeForm.shop_id || !chargeForm.employee_id) {
    ElMessage.warning("请选择店铺和在职负责员工");
    return;
  }
  try {
    await orgApi.createShopCharge(chargeForm);
    chargeDialog.value = false;
    ElMessage.success("已指派店铺负责人");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}
async function deactivateCharge(id: number) {
  if (!(await confirmAction("确认停用该店铺负责接管记录？", "停用接管"))) return;
  await orgApi.deactivateShopCharge(id);
  ElMessage.success("已停用该接管记录");
  await loadAll();
}
async function submitDict() {
  await orgApi.createDict(dictForm);
  dictDialog.value = false;
  Object.assign(dictForm, { dict_type: "", dict_code: "", dict_label: "", sort: 0 });
  ElMessage.success("字典项已创建");
  await loadAll();
}
async function saveCompany() {
  if (!companyForm.value) return;
  await orgApi.updateCompany(companyForm.value);
  ElMessage.success("企业信息已保存");
}

onMounted(loadAll);
</script>
