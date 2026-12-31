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
        <ConfigurableTable table-key="rbac.users" :data="users" v-loading="loading" stripe size="small" empty-text="暂无登录账号">
          <el-table-column prop="id" label="ID" width="65" />
          <el-table-column label="用户名" width="155">
            <template #default="{ row }">
              <span>{{ row.username }}</span>
              <el-tag v-if="isSelfRow(row)" size="small" type="success" effect="plain" style="margin-left: 4px">
                当前
              </el-tag>
            </template>
          </el-table-column>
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
          <el-table-column label="状态" width="120">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "启用" : "停用" }}
              </el-tag>
              <el-tag v-if="isUserLocked(row)" type="danger" size="small" style="margin-left: 4px">
                已锁定
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="最近登录" width="160">
            <template #default="{ row }">{{ formatDateTime(row.last_login_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="265" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="isUserLocked(row)"
                link
                type="warning"
                size="small"
                :loading="isLocked(`unlock:${row.id}`)"
                @click="unlockUser(row)"
              >
                解锁
              </el-button>
              <el-button v-if="!row.is_super_admin" link type="primary" size="small" @click="openAssignRoles(row)">
                分配角色
              </el-button>
              <el-button link type="info" size="small" @click="openEditUser(row)">编辑/改密</el-button>
              <span v-if="!row.is_super_admin && !isSelfRow(row)" class="action-sep" aria-hidden="true" />
              <el-button
                v-if="!row.is_super_admin && !isSelfRow(row)"
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-user:${row.id}`)"
                @click="removeUser(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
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
        <ConfigurableTable table-key="rbac.roles" :data="roles" v-loading="loading" stripe size="small" empty-text="暂无角色">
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
              <el-button
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-role:${row.id}`)"
                @click="removeRole(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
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
            <el-select
              v-model="auditActionFilter"
              placeholder="选择或搜索动作"
              clearable
              filterable
              allow-create
              default-first-option
              style="width: 210px"
              @change="searchAudits"
            >
              <el-option
                v-for="(label, code) in AUDIT_ACTION_MAP"
                :key="code"
                :label="`${label} (${code})`"
                :value="code"
              />
            </el-select>
            <el-input
              v-model="auditBizIdFilter"
              placeholder="业务ID（如订单/单据ID）"
              clearable
              style="width: 175px"
              @keyup.enter="searchAudits"
            />
            <el-button @click="searchAudits">查询</el-button>
            <el-button
              v-if="auditModuleFilter || auditActionFilter || auditBizIdFilter"
              link
              type="info"
              @click="auditModuleFilter = ''; auditActionFilter = ''; auditBizIdFilter = ''; searchAudits()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button @click="loadAudits">刷新</el-button>
          </div>
        </div>
        <ConfigurableTable table-key="rbac.audits" :data="audits" v-loading="auditLoading" stripe size="small" empty-text="暂无审计日志">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="操作人" width="125" show-overflow-tooltip>
            <template #default="{ row }">{{ formatAuditOperator(row) }}</template>
          </el-table-column>
          <el-table-column label="业务模块" width="115">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ AUDIT_MODULE_MAP[row.module] || row.module }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作动作" width="150" show-overflow-tooltip>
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
          <el-table-column label="操作" width="85" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openAuditDetail(row)">详情</el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="auditPage"
            v-model:page-size="auditPageSize"
            :page-sizes="[20, 50, 100]"
            :total="auditTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadAudits"
            @size-change="searchAudits"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Audit Detail Drawer -->
    <el-drawer v-model="auditDetailDrawer" title="审计日志详情" size="560px">
      <template v-if="activeAudit">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="日志 ID">{{ activeAudit.id }}</el-descriptions-item>
          <el-descriptions-item label="操作人">{{ formatAuditOperator(activeAudit) }}</el-descriptions-item>
          <el-descriptions-item label="业务模块">{{ AUDIT_MODULE_MAP[activeAudit.module] || activeAudit.module }}</el-descriptions-item>
          <el-descriptions-item label="操作动作">{{ AUDIT_ACTION_MAP[activeAudit.action] || activeAudit.action }}</el-descriptions-item>
          <el-descriptions-item label="业务 ID">{{ activeAudit.biz_id || "-" }}</el-descriptions-item>
          <el-descriptions-item label="操作时间">{{ formatDateTime(activeAudit.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="TraceID" :span="2">
            <span class="mono">{{ activeAudit.trace_id || "-" }}</span>
          </el-descriptions-item>
        </el-descriptions>
        <div class="audit-json-head">变更快照 (JSON)</div>
        <pre class="audit-json-pre">{{ prettyAuditJson(activeAudit.detail_json) }}</pre>
      </template>
    </el-drawer>

    <!-- Create / Edit User Dialog -->
    <el-dialog
      v-model="userDialog"
      :title="editingUserId ? '编辑登录账号 / 重置密码' : '新建登录账号'"
      width="480px"
      @closed="handleUserDialogClosed"
    >
      <el-form ref="userFormRef" :model="userForm" :rules="userRules" label-width="95px">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="userForm.username" :disabled="Boolean(editingUserId)" placeholder="请输入登录用户名" />
        </el-form-item>
        <el-form-item :label="editingUserId ? '重置密码' : '初始密码'" prop="password">
          <div class="password-field">
            <el-input
              v-model="userForm.password"
              :type="passwordVisible ? 'text' : 'password'"
              :class="{ 'password-input--plain': passwordVisible && Boolean(userForm.password) }"
              autocomplete="new-password"
              :placeholder="editingUserId ? '留空表示不修改密码' : '至少8位，须包含字母和数字'"
            >
              <template #suffix>
                <button
                  type="button"
                  class="password-toggle-btn"
                  :aria-label="passwordVisible ? '隐藏密码' : '显示密码'"
                  @click="passwordVisible = !passwordVisible"
                >
                  <el-icon><Hide v-if="passwordVisible" /><View v-else /></el-icon>
                </button>
              </template>
            </el-input>
            <div class="password-actions">
              <el-button size="small" :icon="Refresh" @click="handleGeneratePassword">随机生成</el-button>
              <el-button size="small" :icon="CopyDocument" :disabled="!userForm.password" @click="copyPassword">
                复制
              </el-button>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="绑定员工">
          <el-select v-model="userForm.employee_id" clearable filterable placeholder="选填，关联在职员工" style="width: 100%">
            <el-option
              v-for="e in bindableEmployees"
              :key="e.id"
              :label="e.status === 1 ? e.name : `${e.name}（已离职）`"
              :value="e.id"
              :disabled="e.status !== 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="数据权限">
          <el-select v-model="userForm.data_scope" :disabled="editingSelf" style="width: 100%">
            <el-option label="仅本人" value="SELF" />
            <el-option label="负责店铺" value="SHOP" />
            <el-option label="全公司" value="COMPANY" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="editingUserId" label="账号状态">
          <el-radio-group v-model="userForm.status" :disabled="editingSelf">
            <el-radio :value="1">启用</el-radio>
            <el-radio :value="0">停用</el-radio>
          </el-radio-group>
          <div v-if="editingSelf" style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
            为防止锁死系统，不可停用或降权当前正在登录的管理员账号
          </div>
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
    <el-dialog
      v-model="roleDialog"
      :title="editingRoleId ? '编辑角色' : '新建角色'"
      width="460px"
      @closed="roleFormRef?.clearValidate()"
    >
      <el-form ref="roleFormRef" :model="roleForm" :rules="roleRules" label-width="90px">
        <el-form-item label="角色编码" prop="role_code">
          <el-input v-model="roleForm.role_code" :disabled="Boolean(editingRoleId)" placeholder="如 sales_mgr" />
        </el-form-item>
        <el-form-item label="角色名称" prop="role_name">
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

    <!-- Assign Role Permissions Dialog (grouped by resource) -->
    <el-dialog v-model="assignPermDialog" :title="`配置角色权限 - ${assignPermTarget?.role_name || ''}`" width="660px">
      <div class="perm-toolbar">
        <el-input
          v-model="permKeyword"
          placeholder="搜索权限名称或编码"
          clearable
          size="small"
          style="width: 220px"
        />
        <div class="perm-toolbar-right">
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            已选 {{ selectedPermIds.length }} / {{ permissions.length }}
          </span>
          <el-button
            size="small"
            @click="selectedPermIds = permissions.filter((p) => p.perm_code !== 'auth:manage').map((p) => p.id)"
          >
            全选业务权限
          </el-button>
          <el-button size="small" @click="selectedPermIds = []">清空</el-button>
        </div>
      </div>

      <div class="perm-groups">
        <div v-for="group in groupedPermissions" :key="group.resource" class="perm-group">
          <div class="perm-group-head">
            <strong>{{ group.label }}</strong>
            <el-button
              v-if="group.selectableIds.length"
              link
              type="primary"
              size="small"
              @click="togglePermGroup(group.selectableIds)"
            >
              {{ isPermGroupAllSelected(group.selectableIds) ? "取消本组" : "全选本组" }}
            </el-button>
          </div>
          <el-checkbox-group v-model="selectedPermIds" class="perm-group-grid">
            <el-checkbox
              v-for="p in group.items"
              :key="p.id"
              :value="p.id"
              :disabled="p.perm_code === 'auth:manage'"
            >
              <span>{{ p.perm_name }}</span>
              <span class="mono" style="margin-left: 4px; font-size: 11px; color: var(--xc-text-muted)">
                ({{ p.perm_code }})
              </span>
            </el-checkbox>
          </el-checkbox-group>
        </div>
        <el-empty v-if="!groupedPermissions.length" description="无匹配权限项" :image-size="50" />
      </div>
      <template #footer>
        <el-button @click="assignPermDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingAssignPerm" @click="submitAssignPerms">保存权限配置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { CopyDocument, Hide, Refresh, View } from "@element-plus/icons-vue";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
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
import { generateRandomPassword, isStrongPassword } from "@/utils/password";
import { confirmAction } from "@/utils/confirm";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";
import { useActionLock } from "@/composables/useActionLock";

const RESOURCE_LABELS: Record<string, string> = {
  order: "销售订单",
  delivery: "发货与退货",
  sample: "客户打样",
  purchase: "采购管理",
  inventory: "库存批次",
  finance: "收款与财务",
  customer: "客户档案",
  supplier: "供应商与报价",
  product: "原料商品",
  org: "组织架构",
  report: "经营报表",
  auth: "权限与审计",
};

const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runRbacLatest } = useLatestAsync();
const { run: runAuditLatest } = useLatestAsync();
const { isBusy: isLocked, runLocked: withLock } = useActionLock();

const canManage = computed(() => authStore.isSuperAdmin);
const canAudit = computed(() => authStore.hasPerm("auth:audit"));
const activeTab = ref<"users" | "roles" | "audits">(canManage.value ? "users" : "audits");
const rbacLoaded = ref(false);
const auditsLoaded = ref(false);

const seedingRoles = ref(false);
const loading = ref(false);
const users = ref<UserAccount[]>([]);
const roles = ref<Role[]>([]);
const permissions = ref<Permission[]>([]);

const auditLoading = ref(false);
const auditModuleFilter = ref("");
const auditActionFilter = ref("");
const auditBizIdFilter = ref("");
const auditPage = ref(1);
const auditPageSize = ref(20);
const auditTotal = ref(0);
const audits = ref<AuditLog[]>([]);
const auditDetailDrawer = ref(false);
const activeAudit = ref<AuditLog | null>(null);

const bindableEmployees = computed(() =>
  appStore.employees.filter(
    (e) => e.status === 1 || (userForm.employee_id !== undefined && e.id === userForm.employee_id),
  ),
);

function isSelfRow(row: UserAccount): boolean {
  return Boolean(authStore.user && row.id === authStore.user.id);
}

function isUserLocked(row: UserAccount): boolean {
  if (typeof row.is_locked === "boolean") return row.is_locked;
  if (!row.locked_until) return false;
  const ts = new Date(row.locked_until).getTime();
  return Number.isFinite(ts) && ts > Date.now();
}

function formatAuditOperator(row: AuditLog): string {
  if (row.operator_name) return row.operator_name;
  if (row.operator_username) return row.operator_username;
  if (row.operator_id) return appStore.employeeName(row.operator_id, null, `账号 #${row.operator_id}`);
  return "系统";
}

function openAuditDetail(row: AuditLog) {
  activeAudit.value = row;
  auditDetailDrawer.value = true;
}

function prettyAuditJson(raw: string | null): string {
  if (!raw) return "{}";
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

const userDialog = ref(false);
const savingUser = ref(false);
const passwordVisible = ref(false);
const userFormRef = ref<FormInstance>();
const editingUserId = ref<number | null>(null);
const editingSelf = computed(
  () => editingUserId.value !== null && authStore.user?.id === editingUserId.value,
);
const userForm = reactive({
  username: "",
  password: "",
  employee_id: undefined as number | undefined,
  data_scope: "SELF",
  status: 1,
});

const userRules = computed<FormRules>(() => ({
  username: [
    { required: true, whitespace: true, message: "请输入用户名", trigger: "blur" },
    { min: 2, message: "用户名长度至少 2 个字符", trigger: "blur" },
  ],
  password: [
    {
      required: !editingUserId.value,
      validator: (_rule, val: string, cb) => {
        if (!editingUserId.value && !val) {
          cb(new Error("请输入初始密码"));
          return;
        }
        if (val && !isStrongPassword(val)) {
          cb(new Error("密码至少 8 位，且必须同时包含字母和数字"));
          return;
        }
        cb();
      },
      trigger: ["blur", "change"],
    },
  ],
}));

const assignRoleDialog = ref(false);
const savingAssignRole = ref(false);
const assignRoleTarget = ref<UserAccount | null>(null);
const selectedRoleIds = ref<number[]>([]);

const roleDialog = ref(false);
const savingRole = ref(false);
const roleFormRef = ref<FormInstance>();
const editingRoleId = ref<number | null>(null);
const roleForm = reactive({
  role_code: "",
  role_name: "",
  data_scope: "SELF",
  remark: "",
});
const roleRules: FormRules = {
  role_code: [
    { required: true, whitespace: true, message: "请填写角色编码", trigger: "blur" },
    { min: 2, message: "角色编码至少 2 个字符", trigger: "blur" },
  ],
  role_name: [{ required: true, whitespace: true, message: "请填写角色名称", trigger: "blur" }],
};

const assignPermDialog = ref(false);
const savingAssignPerm = ref(false);
const assignPermTarget = ref<Role | null>(null);
const selectedPermIds = ref<number[]>([]);
const permKeyword = ref("");

const groupedPermissions = computed(() => {
  const kw = permKeyword.value.trim().toLowerCase();
  const map = new Map<string, Permission[]>();
  for (const p of permissions.value) {
    if (kw) {
      const hay = `${p.perm_name} ${p.perm_code} ${p.resource || ""}`.toLowerCase();
      if (!hay.includes(kw)) continue;
    }
    const resKey = (p.resource || p.perm_code.split(":")[0] || "other").toLowerCase();
    const list = map.get(resKey) || [];
    list.push(p);
    map.set(resKey, list);
  }
  return Array.from(map.entries()).map(([resource, items]) => ({
    resource,
    label: RESOURCE_LABELS[resource] || resource,
    items,
    selectableIds: items.filter((p) => p.perm_code !== "auth:manage").map((p) => p.id),
  }));
});

function isPermGroupAllSelected(ids: number[]): boolean {
  if (!ids.length) return false;
  const set = new Set(selectedPermIds.value);
  return ids.every((id) => set.has(id));
}

function togglePermGroup(ids: number[]) {
  const set = new Set(selectedPermIds.value);
  if (isPermGroupAllSelected(ids)) {
    ids.forEach((id) => set.delete(id));
  } else {
    ids.forEach((id) => set.add(id));
  }
  selectedPermIds.value = Array.from(set);
}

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
  if (!canManage.value) return;
  loading.value = true;
  try {
    const res = await runRbacLatest((signal) =>
      Promise.all([
        authApi.listUsers({ signal }),
        authApi.listRoles({ signal }),
        authApi.listPermissions({ signal }),
      ]),
    );
    if (res.latest && res.data) {
      users.value = res.data[0];
      roles.value = res.data[1];
      permissions.value = res.data[2];
      rbacLoaded.value = true;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loading.value = false;
  }
}

async function loadAudits() {
  if (!canAudit.value) return;
  auditLoading.value = true;
  try {
    const res = await runAuditLatest((signal) =>
      authApi.listAuditLogs(
        {
          page: auditPage.value,
          page_size: auditPageSize.value,
          module: auditModuleFilter.value || undefined,
          action: auditActionFilter.value.trim() || undefined,
          biz_id: auditBizIdFilter.value.trim() || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      audits.value = res.data.items;
      auditTotal.value = res.data.pagination.total;
      auditsLoaded.value = true;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    auditLoading.value = false;
  }
}

function searchAudits() {
  auditPage.value = 1;
  loadAudits();
}

function ensureActiveTabLoaded() {
  if (!canManage.value && activeTab.value !== "audits" && canAudit.value) {
    activeTab.value = "audits";
  }
  if (activeTab.value === "audits") {
    if (canAudit.value && !auditsLoaded.value) void loadAudits();
  } else if (canManage.value && !rbacLoaded.value) {
    void loadRbac();
  }
}

watch([activeTab, canManage, canAudit], () => {
  ensureActiveTabLoaded();
});

function openCreateUser() {
  editingUserId.value = null;
  passwordVisible.value = false;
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
  passwordVisible.value = false;
  Object.assign(userForm, {
    username: row.username,
    password: "",
    employee_id: row.employee_id ?? undefined,
    data_scope: row.data_scope || "SELF",
    status: row.status ?? 1,
  });
  userDialog.value = true;
}

function handleUserDialogClosed() {
  userForm.password = "";
  passwordVisible.value = false;
  userFormRef.value?.clearValidate();
}

function handleGeneratePassword() {
  userForm.password = generateRandomPassword();
  passwordVisible.value = true;
  void userFormRef.value?.validateField("password").catch(() => undefined);
}

function copyTextViaTextarea(text: string): boolean {
  const activeEl = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const container = activeEl?.closest(".el-dialog") ?? document.body;
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "0";
  textarea.style.left = "-9999px";
  textarea.style.opacity = "0";
  textarea.style.pointerEvents = "none";
  container.appendChild(textarea);
  try {
    textarea.focus({ preventScroll: true });
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    textarea.remove();
    activeEl?.focus({ preventScroll: true });
  }
}

async function copyPassword() {
  if (!userForm.password) {
    ElMessage.warning("请先输入或生成密码");
    return;
  }
  let copied = false;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(userForm.password);
      copied = true;
    } catch {
      copied = copyTextViaTextarea(userForm.password);
    }
  } else {
    copied = copyTextViaTextarea(userForm.password);
  }
  if (copied) {
    ElMessage.success("密码已复制到剪贴板");
  } else {
    ElMessage.warning("复制失败，请手动选中密码复制");
  }
}

async function submitUser() {
  const valid = await userFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingUser.value = true;
  try {
    if (editingUserId.value) {
      await authApi.updateUser(editingUserId.value, {
        employee_id: userForm.employee_id ?? null,
        ...(editingSelf.value
          ? {}
          : { data_scope: userForm.data_scope, status: userForm.status }),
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
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingUser.value = false;
  }
}

async function unlockUser(row: UserAccount) {
  if (!(await confirmAction(`确认解除账号「${row.username}」的登录锁定状态？`, "解除锁定"))) return;
  await withLock(`unlock:${row.id}`, async () => {
    try {
      await authApi.unlockUser(row.id);
      ElMessage.success(`账号 ${row.username} 已解锁`);
      await loadRbac();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

async function removeUser(id: number) {
  if (!(await confirmAction("确认删除该登录账号？", "删除账号"))) return;
  await withLock(`del-user:${id}`, async () => {
    try {
      await authApi.deleteUser(id);
      ElMessage.success("账号已删除");
      await loadRbac();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

function openAssignRoles(row: UserAccount) {
  assignRoleTarget.value = row;
  const activeRoleIds = new Set(roles.value.map((r) => r.id));
  selectedRoleIds.value = (row.role_ids || []).filter((rid) => activeRoleIds.has(rid));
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
  } catch {
    // Error toast handled by interceptor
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
  const valid = await roleFormRef.value?.validate().catch(() => false);
  if (!valid) return;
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
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingRole.value = false;
  }
}

async function removeRole(id: number) {
  if (!(await confirmAction("确认删除该角色？删除后已分配该角色的账号将自动失效该角色权限。", "删除角色"))) return;
  await withLock(`del-role:${id}`, async () => {
    try {
      await authApi.deleteRole(id);
      ElMessage.success("角色已删除");
      await loadRbac();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

function openAssignPerms(row: Role) {
  assignPermTarget.value = row;
  selectedPermIds.value = [...(row.permission_ids || [])];
  permKeyword.value = "";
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
  } catch {
    // Error toast handled by interceptor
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
        ? `已补齐 ${created.length} 个预设岗位角色（销售员/店长/经理/采购员/仓管员/财务）`
        : "全部预设岗位角色均已存在",
    );
    await loadRbac();
  } catch {
    // Error toast handled by interceptor
  } finally {
    seedingRoles.value = false;
  }
}

onMounted(() => {
  ensureActiveTabLoaded();
});
</script>

<style scoped>
.password-field {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.password-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.password-actions > .el-button + .el-button {
  margin-left: 0;
}

.password-input--plain :deep(.el-input__inner) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.password-toggle-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--xc-text-muted);
  cursor: pointer;
  transition: color 140ms var(--xc-ease);
}

.password-toggle-btn:hover {
  color: var(--xc-text);
}

.perm-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.perm-toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.perm-groups {
  max-height: 400px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-right: 4px;
}

.perm-group {
  border: 1px solid var(--xc-border);
  border-radius: 8px;
  padding: 10px 12px;
  background: var(--xc-surface-soft);
}

.perm-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--xc-text);
}

.perm-group-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.audit-json-head {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
  color: var(--xc-text);
}

.audit-json-pre {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-soft);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
