<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Users -->
      <el-tab-pane v-if="canManage" label="登录账号" name="users">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadRbac">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateUser">新建登录账号</el-button>
          </div>
        </div>
        <el-table :data="users" v-loading="loading" stripe size="small" empty-text="暂无登录账号">
          <el-table-column prop="id" label="ID" width="65" />
          <el-table-column prop="username" label="用户名" width="130" />
          <el-table-column label="绑定员工" width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.employee_id, null, "-") }}</template>
          </el-table-column>
          <el-table-column label="角色" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag v-if="row.is_super_admin" type="danger" size="small">超级管理员</el-tag>
              <template v-else-if="row.role_ids?.length">
                <el-tag
                  v-for="rid in row.role_ids"
                  :key="rid"
                  size="small"
                  type="primary"
                  style="margin-right: 4px"
                >
                  {{ roleNameById(rid) }}
                </el-tag>
              </template>
              <span v-else style="color: var(--xc-text-muted)">未分配角色</span>
            </template>
          </el-table-column>
          <el-table-column label="数据范围" width="105">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ DATA_SCOPE_MAP[row.data_scope] || row.data_scope }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "启用" : "停用" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="最近登录" width="160">
            <template #default="{ row }">{{ formatDateTime(row.last_login_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button v-if="!row.is_super_admin" link type="primary" size="small" @click="openAssignRoles(row)">
                分配角色
              </el-button>
              <el-button link type="info" size="small" @click="openEditUser(row)">编辑/改密</el-button>
              <span v-if="!row.is_super_admin" class="action-sep" aria-hidden="true" />
              <el-button v-if="!row.is_super_admin" link type="danger" size="small" @click="removeUser(row.id)">
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Roles -->
      <el-tab-pane v-if="canManage" label="角色管理" name="roles">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadRbac">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button :loading="seedingRoles" @click="seedPresets">初始化预设岗位角色</el-button>
            <el-button type="primary" icon="Plus" @click="openCreateRole">新建角色</el-button>
          </div>
        </div>
        <el-table :data="roles" v-loading="loading" stripe size="small" empty-text="暂无角色">
          <el-table-column prop="id" label="ID" width="65" />
          <el-table-column prop="role_code" label="角色编码" width="140" class-name="mono" />
          <el-table-column prop="role_name" label="角色名称" width="140" />
          <el-table-column label="数据权限" width="110">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ DATA_SCOPE_MAP[row.data_scope] || row.data_scope }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="已配权限" width="105" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="(row.permission_ids?.length || 0) > 0 ? 'success' : 'info'">
                {{ row.permission_ids?.length || 0 }} 项
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="210" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openAssignPerms(row)">配置权限</el-button>
              <el-button link type="info" size="small" @click="openEditRole(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button link type="danger" size="small" @click="removeRole(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Audit Logs -->
      <el-tab-pane v-if="canAudit" label="安全审计日志" name="audits">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select
              v-model="auditModuleFilter"
              placeholder="全部业务模块"
              clearable
              style="width: 155px"
              @change="searchAudits"
            >
              <el-option v-for="(label, code) in AUDIT_MODULE_MAP" :key="code" :label="label" :value="code" />
            </el-select>
            <el-input
              v-model="auditActionFilter"
              placeholder="筛选动作（如 create / ship）"
              clearable
              style="width: 210px"
              @keyup.enter="searchAudits"
            />
            <el-button @click="searchAudits">查询</el-button>
            <el-button
              v-if="auditModuleFilter || auditActionFilter"
              link
              type="info"
              @click="auditModuleFilter = ''; auditActionFilter = ''; searchAudits()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button @click="loadAudits">刷新</el-button>
          </div>
        </div>
        <el-table :data="audits" v-loading="auditLoading" stripe size="small" empty-text="暂无审计日志">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="操作人" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.operator_id, null, "系统") }}</template>
          </el-table-column>
          <el-table-column label="业务模块" width="115">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ AUDIT_MODULE_MAP[row.module] || row.module }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作动作" width="135">
            <template #default="{ row }">{{ AUDIT_ACTION_MAP[row.action] || row.action }}</template>
          </el-table-column>
          <el-table-column prop="biz_id" label="业务ID" width="90" class-name="mono" />
          <el-table-column label="变更详情" min-width="230" show-overflow-tooltip>
            <template #default="{ row }">{{ formatAuditDetail(row.detail_json) }}</template>
          </el-table-column>
          <el-table-column prop="trace_id" label="TraceID" width="120" class-name="mono" show-overflow-tooltip>
            <template #default="{ row }">{{ row.trace_id ? row.trace_id.slice(0, 10) : "-" }}</template>
          </el-table-column>
          <el-table-column label="操作时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="auditPage"
            :page-size="20"
            :total="auditTotal"
            layout="total, prev, pager, next"
            @current-change="loadAudits"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Create / Edit User Dialog -->
    <el-dialog v-model="userDialog" :title="editingUserId ? '编辑登录账号 / 重置密码' : '新建登录账号'" width="480px">
      <el-form :model="userForm" label-width="95px">
        <el-form-item label="用户名" required>
          <el-input v-model="userForm.username" :disabled="Boolean(editingUserId)" placeholder="请输入登录用户名" />
        </el-form-item>
        <el-form-item :label="editingUserId ? '重置密码' : '初始密码'" :required="!editingUserId">
          <el-input
            v-model="userForm.password"
            type="password"
            show-password
            :placeholder="editingUserId ? '留空表示不修改密码' : '至少8位，须包含字母和数字'"
          />
        </el-form-item>
        <el-form-item label="绑定员工">
          <el-select v-model="userForm.employee_id" clearable filterable placeholder="选填，关联在职员工" style="width: 100%">
            <el-option v-for="e in appStore.employees" :key="e.id" :label="e.name" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="数据权限">
          <el-select v-model="userForm.data_scope" style="width: 100%">
            <el-option label="仅本人" value="SELF" />
            <el-option label="负责店铺" value="SHOP" />
            <el-option label="全公司" value="COMPANY" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="editingUserId" label="账号状态">
          <el-radio-group v-model="userForm.status">
            <el-radio :value="1">启用</el-radio>
            <el-radio :value="0">停用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingUser" @click="submitUser">保存</el-button>
      </template>
    </el-dialog>

    <!-- Assign User Roles Dialog -->
    <el-dialog v-model="assignRoleDialog" :title="`分配角色 - ${assignRoleTarget?.username || ''}`" width="460px">
      <el-checkbox-group v-model="selectedRoleIds" style="display: flex; flex-direction: column; gap: 10px">
        <el-checkbox v-for="r in roles" :key="r.id" :value="r.id">
          {{ r.role_name }}（{{ r.role_code }} · {{ DATA_SCOPE_MAP[r.data_scope] || r.data_scope }}）
        </el-checkbox>
      </el-checkbox-group>
      <el-empty v-if="!roles.length" description="请先在「角色管理」中新建角色" :image-size="55" />
      <template #footer>
        <el-button @click="assignRoleDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingAssignRole" @click="submitAssignRoles">保存角色分配</el-button>
      </template>
    </el-dialog>

    <!-- Create / Edit Role Dialog -->
    <el-dialog v-model="roleDialog" :title="editingRoleId ? '编辑角色' : '新建角色'" width="460px">
      <el-form :model="roleForm" label-width="90px">
        <el-form-item label="角色编码" required>
          <el-input v-model="roleForm.role_code" :disabled="Boolean(editingRoleId)" placeholder="如 sales_mgr" />
        </el-form-item>
        <el-form-item label="角色名称" required>
          <el-input v-model="roleForm.role_name" placeholder="如 销售主管" />
        </el-form-item>
        <el-form-item label="数据范围">
          <el-select v-model="roleForm.data_scope" style="width: 100%">
            <el-option label="仅本人" value="SELF" />
            <el-option label="负责店铺" value="SHOP" />
            <el-option label="全公司" value="COMPANY" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="roleForm.remark" placeholder="选填，描述角色职责" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="roleDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingRole" @click="submitRole">保存</el-button>
      </template>
    </el-dialog>

    <!-- Assign Role Permissions Dialog -->
    <el-dialog v-model="assignPermDialog" :title="`配置角色权限 - ${assignPermTarget?.role_name || ''}`" width="600px">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px">
        <span style="font-size: 12px; color: var(--xc-text-muted)">
          已选择 {{ selectedPermIds.length }} / {{ permissions.length }} 项权限
        </span>
        <div>
          <el-button size="small" @click="selectedPermIds = permissions.map((p) => p.id)">全选</el-button>
          <el-button size="small" @click="selectedPermIds = []">清空</el-button>
        </div>
      </div>
      <div style="max-height: 360px; overflow-y: auto; padding-right: 6px">
        <el-checkbox-group v-model="selectedPermIds" style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px">
          <el-checkbox v-for="p in permissions" :key="p.id" :value="p.id">
            <span>{{ p.perm_name }}</span>
            <span class="mono" style="margin-left: 4px; font-size: 11px; color: var(--xc-text-muted)">
              ({{ p.perm_code }})
            </span>
          </el-checkbox>
        </el-checkbox-group>
      </div>
      <template #footer>
        <el-button @click="assignPermDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingAssignPerm" @click="submitAssignPerms">保存权限配置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { authApi } from "@/api/auth";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { AuditLog, Permission, Role, UserAccount } from "@/types/api";
import {
  AUDIT_ACTION_MAP,
  AUDIT_MODULE_MAP,
  DATA_SCOPE_MAP,
  formatDateTime,
} from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const authStore = useAuthStore();
const canManage = computed(() => authStore.hasPerm("auth:manage"));
const canAudit = computed(() => authStore.hasPerm("auth:audit"));
const activeTab = ref(canManage.value ? "users" : "audits");
const seedingRoles = ref(false);
const loading = ref(false);
const users = ref<UserAccount[]>([]);
const roles = ref<Role[]>([]);
const permissions = ref<Permission[]>([]);

const auditLoading = ref(false);
const auditModuleFilter = ref("");
const auditActionFilter = ref("");
const auditPage = ref(1);
const auditTotal = ref(0);
const audits = ref<AuditLog[]>([]);

const userDialog = ref(false);
const savingUser = ref(false);
const editingUserId = ref<number | null>(null);
const userForm = reactive({
  username: "",
  password: "",
  employee_id: undefined as number | undefined,
  data_scope: "SELF",
  status: 1,
});

const assignRoleDialog = ref(false);
const savingAssignRole = ref(false);
const assignRoleTarget = ref<UserAccount | null>(null);
const selectedRoleIds = ref<number[]>([]);

const roleDialog = ref(false);
const savingRole = ref(false);
const editingRoleId = ref<number | null>(null);
const roleForm = reactive({
  role_code: "",
  role_name: "",
  data_scope: "SELF",
  remark: "",
});

const assignPermDialog = ref(false);
const savingAssignPerm = ref(false);
const assignPermTarget = ref<Role | null>(null);
const selectedPermIds = ref<number[]>([]);

function roleNameById(roleId: number): string {
  return roles.value.find((r) => r.id === roleId)?.role_name || `角色 #${roleId}`;
}

function formatAuditDetail(raw: string | null): string {
  if (!raw) return "-";
  try {
    const obj = JSON.parse(raw) as Record<string, unknown>;
    return Object.entries(obj)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(",") : String(v)}`)
      .join(" · ");
  } catch {
    return raw;
  }
}

async function loadRbac() {
  loading.value = true;
  try {
    const [u, r, p] = await Promise.all([
      authApi.listUsers(),
      authApi.listRoles(),
      authApi.listPermissions(),
    ]);
    users.value = u;
    roles.value = r;
    permissions.value = p;
  } finally {
    loading.value = false;
  }
}

async function loadAudits() {
  auditLoading.value = true;
  try {
    const res = await authApi.listAuditLogs({
      page: auditPage.value,
      page_size: 20,
      module: auditModuleFilter.value || undefined,
      action: auditActionFilter.value.trim() || undefined,
    });
    audits.value = res.items;
    auditTotal.value = res.pagination.total;
  } finally {
    auditLoading.value = false;
  }
}

function searchAudits() {
  auditPage.value = 1;
  loadAudits();
}

function openCreateUser() {
  editingUserId.value = null;
  Object.assign(userForm, {
    username: "",
    password: "",
    employee_id: undefined,
    data_scope: "SELF",
    status: 1,
  });
  userDialog.value = true;
}

function openEditUser(row: UserAccount) {
  editingUserId.value = row.id;
  Object.assign(userForm, {
    username: row.username,
    password: "",
    employee_id: row.employee_id ?? undefined,
    data_scope: row.data_scope || "SELF",
    status: row.status ?? 1,
  });
  userDialog.value = true;
}

async function submitUser() {
  const isStrongPwd = (p: string) => p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p);
  if (!editingUserId.value && (!userForm.username.trim() || !isStrongPwd(userForm.password))) {
    ElMessage.warning("请填写用户名及强密码（至少 8 位且包含字母和数字）");
    return;
  }
  if (editingUserId.value && userForm.password && !isStrongPwd(userForm.password)) {
    ElMessage.warning("新密码至少 8 位，且必须同时包含字母和数字");
    return;
  }
  savingUser.value = true;
  try {
    if (editingUserId.value) {
      await authApi.updateUser(editingUserId.value, {
        employee_id: userForm.employee_id ?? null,
        data_scope: userForm.data_scope,
        status: userForm.status,
        ...(userForm.password ? { new_password: userForm.password } : {}),
      });
      ElMessage.success("账号已更新");
    } else {
      await authApi.createUser({
        username: userForm.username.trim(),
        password: userForm.password,
        employee_id: userForm.employee_id,
        data_scope: userForm.data_scope,
      });
      ElMessage.success("账号已创建");
    }
    userDialog.value = false;
    await loadRbac();
  } finally {
    savingUser.value = false;
  }
}

async function removeUser(id: number) {
  if (!(await confirmAction("确认删除该登录账号？", "删除账号"))) return;
  await authApi.deleteUser(id);
  ElMessage.success("账号已删除");
  await loadRbac();
}

function openAssignRoles(row: UserAccount) {
  assignRoleTarget.value = row;
  selectedRoleIds.value = [...(row.role_ids || [])];
  assignRoleDialog.value = true;
}

async function submitAssignRoles() {
  if (!assignRoleTarget.value) return;
  savingAssignRole.value = true;
  try {
    await authApi.assignUserRoles(assignRoleTarget.value.id, selectedRoleIds.value);
    assignRoleDialog.value = false;
    ElMessage.success("角色分配已更新");
    await loadRbac();
  } finally {
    savingAssignRole.value = false;
  }
}

function openCreateRole() {
  editingRoleId.value = null;
  Object.assign(roleForm, {
    role_code: "",
    role_name: "",
    data_scope: "SELF",
    remark: "",
  });
  roleDialog.value = true;
}

function openEditRole(row: Role) {
  editingRoleId.value = row.id;
  Object.assign(roleForm, {
    role_code: row.role_code,
    role_name: row.role_name,
    data_scope: row.data_scope || "SELF",
    remark: row.remark || "",
  });
  roleDialog.value = true;
}

async function submitRole() {
  if (!roleForm.role_code.trim() || !roleForm.role_name.trim()) {
    ElMessage.warning("请填写角色编码和角色名称");
    return;
  }
  savingRole.value = true;
  try {
    if (editingRoleId.value) {
      await authApi.updateRole(editingRoleId.value, {
        role_name: roleForm.role_name.trim(),
        data_scope: roleForm.data_scope,
        remark: roleForm.remark.trim(),
      });
      ElMessage.success("角色已更新");
    } else {
      await authApi.createRole({
        role_code: roleForm.role_code.trim(),
        role_name: roleForm.role_name.trim(),
        data_scope: roleForm.data_scope,
        remark: roleForm.remark.trim(),
      });
      ElMessage.success("角色已创建");
    }
    roleDialog.value = false;
    await loadRbac();
  } finally {
    savingRole.value = false;
  }
}

async function removeRole(id: number) {
  if (!(await confirmAction("确认删除该角色？", "删除角色"))) return;
  await authApi.deleteRole(id);
  ElMessage.success("角色已删除");
  await loadRbac();
}

function openAssignPerms(row: Role) {
  assignPermTarget.value = row;
  selectedPermIds.value = [...(row.permission_ids || [])];
  assignPermDialog.value = true;
}

async function submitAssignPerms() {
  if (!assignPermTarget.value) return;
  savingAssignPerm.value = true;
  try {
    await authApi.assignRolePermissions(assignPermTarget.value.id, selectedPermIds.value);
    assignPermDialog.value = false;
    ElMessage.success("角色权限配置已保存");
    await loadRbac();
  } finally {
    savingAssignPerm.value = false;
  }
}

async function seedPresets() {
  seedingRoles.value = true;
  try {
    const created = await authApi.seedPresetRoles();
    ElMessage.success(
      created.length
        ? `已补齐 ${created.length} 个预设岗位角色（销售员/店长/采购员/仓管员/财务）`
        : "全部预设岗位角色均已存在",
    );
    await loadRbac();
  } finally {
    seedingRoles.value = false;
  }
}

onMounted(async () => {
  const tasks: Promise<unknown>[] = [];
  if (canManage.value) tasks.push(loadRbac());
  if (canAudit.value) tasks.push(loadAudits());
  await Promise.all(tasks);
});
</script>
