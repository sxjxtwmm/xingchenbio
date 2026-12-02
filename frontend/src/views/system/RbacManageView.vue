<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Users -->
      <el-tab-pane label="登录账号" name="users">
        <div class="page-toolbar">
          <el-button type="primary" @click="userDialog = true">新建登录账号</el-button>
        </div>
        <el-table :data="users" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="username" label="用户名" width="140" />
          <el-table-column label="绑定员工" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.employee_id, null, "-") }}</template>
          </el-table-column>
          <el-table-column prop="data_scope" label="数据范围" width="110">
            <template #default="{ row }"><el-tag size="small">{{ row.data_scope }}</el-tag></template>
          </el-table-column>
          <el-table-column label="超管" width="75">
            <template #default="{ row }">{{ row.is_super_admin ? "是" : "否" }}</template>
          </el-table-column>
          <el-table-column label="最近登录" width="165">
            <template #default="{ row }">{{ formatDateTime(row.last_login_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button v-if="!row.is_super_admin" link type="danger" size="small" @click="removeUser(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Roles -->
      <el-tab-pane label="角色管理" name="roles">
        <div class="page-toolbar">
          <el-button type="primary" @click="roleDialog = true">新建角色</el-button>
        </div>
        <el-table :data="roles" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="role_code" label="角色编码" width="150" class-name="mono" />
          <el-table-column prop="role_name" label="角色名称" width="150" />
          <el-table-column prop="data_scope" label="数据权限" width="110" />
          <el-table-column prop="remark" label="备注" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="danger" size="small" @click="removeRole(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Audit Logs -->
      <el-tab-pane label="安全审计日志" name="audits">
        <el-table :data="audits" stripe size="small">
          <el-table-column prop="id" label="ID" width="75" />
          <el-table-column prop="module" label="模块" width="100" />
          <el-table-column prop="action" label="动作" width="110" />
          <el-table-column prop="biz_id" label="业务ID" width="100" />
          <el-table-column prop="trace_id" label="TraceID" min-width="180" class-name="mono" show-overflow-tooltip />
          <el-table-column label="操作时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="userDialog" title="新建登录账号" width="460px">
      <el-form :model="userForm" label-width="95px">
        <el-form-item label="用户名" required><el-input v-model="userForm.username" /></el-form-item>
        <el-form-item label="初始密码" required><el-input v-model="userForm.password" type="password" show-password /></el-form-item>
        <el-form-item label="绑定员工">
          <el-select v-model="userForm.employee_id" clearable style="width: 100%">
            <el-option v-for="e in appStore.employees" :key="e.id" :label="e.name" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="数据权限">
          <el-select v-model="userForm.data_scope" style="width: 100%">
            <el-option label="仅本人 (SELF)" value="SELF" />
            <el-option label="负责店铺 (SHOP)" value="SHOP" />
            <el-option label="全公司 (COMPANY)" value="COMPANY" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userDialog = false">取消</el-button>
        <el-button type="primary" @click="submitUser">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="roleDialog" title="新建角色" width="440px">
      <el-form :model="roleForm" label-width="90px">
        <el-form-item label="角色编码" required><el-input v-model="roleForm.role_code" placeholder="如 sales_mgr" /></el-form-item>
        <el-form-item label="角色名称" required><el-input v-model="roleForm.role_name" placeholder="销售主管" /></el-form-item>
        <el-form-item label="数据范围">
          <el-select v-model="roleForm.data_scope" style="width: 100%">
            <el-option label="SELF" value="SELF" />
            <el-option label="SHOP" value="SHOP" />
            <el-option label="COMPANY" value="COMPANY" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="roleDialog = false">取消</el-button>
        <el-button type="primary" @click="submitRole">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { authApi } from "@/api/auth";
import { useAppStore } from "@/stores/app";
import type { AuditLog, Role, UserAccount } from "@/types/api";
import { formatDateTime } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const activeTab = ref("users");
const users = ref<UserAccount[]>([]);
const roles = ref<Role[]>([]);
const audits = ref<AuditLog[]>([]);

const userDialog = ref(false);
const roleDialog = ref(false);

const userForm = reactive({
  username: "",
  password: "",
  employee_id: undefined as number | undefined,
  data_scope: "SELF",
});
const roleForm = reactive({ role_code: "", role_name: "", data_scope: "SELF" });

async function loadAll() {
  const [u, r, a] = await Promise.all([
    authApi.listUsers(),
    authApi.listRoles(),
    authApi.listAuditLogs({ page_size: 50 }),
  ]);
  users.value = u;
  roles.value = r;
  audits.value = a.items;
}

async function submitUser() {
  await authApi.createUser(userForm);
  userDialog.value = false;
  Object.assign(userForm, { username: "", password: "", employee_id: undefined, data_scope: "SELF" });
  ElMessage.success("账号已创建");
  await loadAll();
}
async function removeUser(id: number) {
  if (!(await confirmAction("确认删除该登录账号？", "删除账号"))) return;
  await authApi.deleteUser(id);
  ElMessage.success("账号已删除");
  await loadAll();
}
async function submitRole() {
  await authApi.createRole(roleForm);
  roleDialog.value = false;
  Object.assign(roleForm, { role_code: "", role_name: "", data_scope: "SELF" });
  ElMessage.success("角色已创建");
  await loadAll();
}
async function removeRole(id: number) {
  if (!(await confirmAction("确认删除该角色？", "删除角色"))) return;
  await authApi.deleteRole(id);
  ElMessage.success("角色已删除");
  await loadAll();
}

onMounted(loadAll);
</script>
