<template>
  <!-- Edit Order Consignee & Remark Dialog -->
  <el-dialog
    :model-value="editVisible"
    :title="`编辑订单：${editForm.order_no}`"
    width="560px"
    @update:model-value="emit('update:editVisible', $event)"
    @closed="editFormRef?.clearValidate()"
  >
    <el-alert
      v-if="isEditConsigneeLocked"
      type="info"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
      title="该订单已发货，收货人、电话及地址已锁定不可修改，仅允许更新订单备注。"
    />
    <el-form ref="editFormRef" :model="editForm" label-width="90px">
      <el-form-item label="收货人">
        <el-input v-model="editForm.consignee" maxlength="50" :disabled="isEditConsigneeLocked" placeholder="请输入收货人姓名" />
      </el-form-item>
      <el-form-item label="收货电话">
        <el-input v-model="editForm.consignee_phone" maxlength="20" :disabled="isEditConsigneeLocked" placeholder="请输入收货联系电话" />
      </el-form-item>
      <el-form-item label="收货地址">
        <el-input v-if="isEditConsigneeLocked" :model-value="editForm.consignee_address" disabled />
        <AddressInput v-else v-model="editForm.consignee_address" layout="stack" />
      </el-form-item>
      <el-form-item label="订单备注">
        <el-input v-model="editForm.remark" type="textarea" :rows="3" maxlength="500" placeholder="请输入订单备注" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:editVisible', false)">取消</el-button>
      <el-button type="primary" :loading="savingEdit" @click="submitEditOrder">保存修改</el-button>
    </template>
  </el-dialog>

  <!-- Assign Sales Dialog -->
  <el-dialog
    :model-value="assignVisible"
    :title="`改派归属销售：${assignForm.order_no}`"
    width="440px"
    @update:model-value="emit('update:assignVisible', $event)"
    @closed="assignFormRef?.clearValidate()"
  >
    <el-form ref="assignFormRef" :model="assignForm" :rules="assignRules" label-width="88px">
      <el-form-item label="目标销售" prop="employee_id">
        <el-select v-model="assignForm.employee_id" filterable placeholder="请选择在职员工" style="width: 100%">
          <el-option v-for="e in appStore.activeEmployees" :key="e.id" :label="e.name" :value="e.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="改派原因">
        <el-input v-model="assignForm.reason" maxlength="255" placeholder="选填，将写入审计日志" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:assignVisible', false)">取消</el-button>
      <el-button type="primary" :loading="assigning" @click="submitAssignSales">确认改派</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orderApi } from "@/api/order";
import AddressInput from "@/components/AddressInput.vue";
import { useAppStore } from "@/stores/app";
import type { OrderInfo } from "@/types/api";

const props = defineProps<{
  editVisible: boolean;
  assignVisible: boolean;
  targetOrder: OrderInfo | null;
}>();

const emit = defineEmits<{
  (e: "update:editVisible", value: boolean): void;
  (e: "update:assignVisible", value: boolean): void;
  (e: "success", orderId: number): void;
}>();

const appStore = useAppStore();

const editFormRef = ref<FormInstance>();
const savingEdit = ref(false);
const editForm = reactive({
  id: 0,
  order_no: "",
  order_status: "PAID" as OrderInfo["order_status"],
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  remark: "",
});
const isEditConsigneeLocked = computed(() =>
  ["DELIVERED", "PARTIAL_DELIVERED"].includes(editForm.order_status),
);

const assignFormRef = ref<FormInstance>();
const assigning = ref(false);
const assignForm = reactive({
  id: 0,
  order_no: "",
  employee_id: undefined as number | undefined,
  reason: "",
});
const assignRules: FormRules = {
  employee_id: [{ required: true, message: "请选择目标归属销售", trigger: "change" }],
};

watch(
  () => [props.editVisible, props.targetOrder] as const,
  ([open, row]) => {
    if (open && row) {
      editForm.id = row.id;
      editForm.order_no = row.order_no;
      editForm.order_status = row.order_status;
      editForm.consignee = row.consignee || "";
      editForm.consignee_phone = (row.consignee_phone || "").slice(0, 20);
      editForm.consignee_address = row.consignee_address || "";
      editForm.remark = row.remark || "";
    }
  },
);

watch(
  () => [props.assignVisible, props.targetOrder] as const,
  ([open, row]) => {
    if (open && row) {
      assignForm.id = row.id;
      assignForm.order_no = row.order_no;
      assignForm.employee_id = row.employee_id ?? undefined;
      assignForm.reason = "";
    }
  },
);

async function submitEditOrder() {
  if (!editForm.id) return;
  savingEdit.value = true;
  try {
    const payload = isEditConsigneeLocked.value
      ? { remark: editForm.remark.trim() }
      : {
          consignee: editForm.consignee.trim(),
          consignee_phone: editForm.consignee_phone.trim(),
          consignee_address: editForm.consignee_address.trim(),
          remark: editForm.remark.trim(),
        };
    await orderApi.update(editForm.id, payload);
    ElMessage.success(isEditConsigneeLocked.value ? "订单备注已更新" : "订单收货信息与备注已更新");
    emit("success", editForm.id);
    emit("update:editVisible", false);
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingEdit.value = false;
  }
}

async function submitAssignSales() {
  const valid = await assignFormRef.value?.validate().catch(() => false);
  if (!valid || !assignForm.id || !assignForm.employee_id) return;
  assigning.value = true;
  try {
    await orderApi.assignSales(assignForm.id, assignForm.employee_id, assignForm.reason.trim());
    ElMessage.success("归属销售已更新");
    emit("success", assignForm.id);
    emit("update:assignVisible", false);
  } catch {
    // Error toast handled by interceptor
  } finally {
    assigning.value = false;
  }
}
</script>
