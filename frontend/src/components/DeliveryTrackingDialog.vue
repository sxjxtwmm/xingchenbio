<template>
  <el-dialog
    :model-value="modelValue"
    :title="isEditMode ? '修改快递单号' : '上传快递单号'"
    width="460px"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
    @closed="onClosed"
  >
    <el-form ref="formRef" :model="form" :rules="rules" label-width="88px" @submit.prevent>
      <el-form-item label="发货单号">
        <span class="dialog-delivery-no mono tabular">{{ delivery?.delivery_no || "-" }}</span>
      </el-form-item>
      <el-form-item label="物流公司" prop="logistics_company">
        <el-select v-model="form.logistics_company" placeholder="请选择物流公司" style="width: 100%">
          <el-option
            v-for="company in LOGISTICS_COMPANY_OPTIONS"
            :key="company"
            :label="company"
            :value="company"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="快递单号" prop="tracking_no">
        <el-input
          v-model="form.tracking_no"
          maxlength="64"
          clearable
          placeholder="请输入快递/物流运单号"
          @keyup.enter="handleSubmit"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="handleSubmit">
        {{ isEditMode ? "保存修改" : "确认上传" }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import {
  DEFAULT_LOGISTICS_COMPANY,
  LOGISTICS_COMPANY_OPTIONS,
  type LogisticsCompany,
} from "@/constants/enums";
import type { DeliveryNote } from "@/types/api";
import { rethrowUnexpectedError } from "@/utils/contract";

export interface DeliveryTrackingTarget {
  id: number;
  delivery_no: string;
  logistics_company?: string;
  tracking_no?: string;
}

const props = defineProps<{
  modelValue: boolean;
  delivery: DeliveryTrackingTarget | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success", updated: DeliveryNote): void;
}>();

const formRef = ref<FormInstance>();
const submitting = ref(false);

const form = reactive({
  logistics_company: DEFAULT_LOGISTICS_COMPANY as LogisticsCompany,
  tracking_no: "",
});

const isEditMode = computed(() => Boolean((props.delivery?.tracking_no || "").trim()));

function isKnownCompany(value?: string): value is LogisticsCompany {
  return Boolean(
    value && (LOGISTICS_COMPANY_OPTIONS as readonly string[]).includes(value),
  );
}

const rules: FormRules = {
  logistics_company: [{ required: true, message: "请选择物流公司", trigger: "change" }],
  tracking_no: [
    {
      required: true,
      validator: (_rule, value: string, callback) => {
        if (!(value || "").trim()) {
          callback(new Error("请输入快递单号"));
          return;
        }
        callback();
      },
      trigger: ["blur", "change"],
    },
  ],
};

function syncFormFromDelivery() {
  const company = props.delivery?.logistics_company?.trim();
  form.logistics_company = isKnownCompany(company) ? company : DEFAULT_LOGISTICS_COMPANY;
  form.tracking_no = (props.delivery?.tracking_no || "").trim();
  formRef.value?.clearValidate();
}

watch(
  () => [props.modelValue, props.delivery] as const,
  ([visible]) => {
    if (visible) {
      syncFormFromDelivery();
    }
  },
  { immediate: true },
);

function onClosed() {
  formRef.value?.clearValidate();
}

async function handleSubmit() {
  if (!props.delivery || submitting.value) return;
  const valid = await new Promise<boolean>((resolve) => {
    if (!formRef.value) {
      resolve(false);
      return;
    }
    formRef.value.validate((ok) => resolve(ok));
  });
  if (!valid) return;

  submitting.value = true;
  try {
    const updated = await fulfillmentApi.updateDeliveryTracking(props.delivery.id, {
      logistics_company: form.logistics_company,
      tracking_no: form.tracking_no.trim(),
    });
    ElMessage.success(isEditMode.value ? "快递单号已更新" : "快递单号已上传");
    emit("update:modelValue", false);
    emit("success", updated);
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.dialog-delivery-no {
  color: var(--xc-text);
  font-size: 13px;
  font-weight: 500;
}
</style>
