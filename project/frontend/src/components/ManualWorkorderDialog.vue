<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { AlertCircle, Send } from 'lucide-vue-next'
import { ElMessage } from 'element-plus'
import { api, ApiError } from '@/services/api'
import type { WorkOrder } from '@/types'
import type { ManualWorkorderOptions, ManualWorkorderPrefill } from '@/types/demo'
import { shortReference, errorText, inventoryOf, optionalNumber, siteId, siteName } from '@/utils/domain'
import OperatorPicker from './OperatorPicker.vue'
import AiAdvicePanel from './AiAdvicePanel.vue'

const props = defineProps<{ modelValue: boolean; prefill?: ManualWorkorderPrefill | null }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; saved: [order: WorkOrder]; 'open-order': [order: WorkOrder]; closed: [] }>()
const options = ref<ManualWorkorderOptions>({ sites: [], routes: [], operators: [] })
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const created = ref<WorkOrder | null>(null)
const uncertain = ref(false)
const form = reactive({ source_site_id: '', target_site_id: '', planned_quantity: 5, assignee_id: '', reason: '' })
let optionsSerial = 0
let retryKey = ''
let retryFingerprint = ''

const openRoutes = computed(() => options.value.routes.filter((route) => Boolean(route.is_open)))
const availableTargets = computed(() => options.value.sites.filter((site) => openRoutes.value.some((route) => String(route.source_site_id) === form.source_site_id && String(route.target_site_id) === String(siteId(site)))))
const selectedRoute = computed(() => openRoutes.value.find((route) => String(route.source_site_id) === form.source_site_id && String(route.target_site_id) === form.target_site_id))
const eligible = computed(() => options.value.operators.filter((operator) => operator.capacity >= form.planned_quantity))
const selectedOperator = computed(() => eligible.value.find((operator) => String(operator.id) === form.assignee_id))
const routeLimit = computed(() => Math.min(optionalNumber(selectedRoute.value?.personnel_capacity) ?? Infinity, optionalNumber(selectedRoute.value?.vehicle_capacity) ?? Infinity))
const createBlock = computed(() => {
  if (!selectedRoute.value) return '没有匹配调出、调入方向的开放路线'
  if (!Number.isInteger(form.planned_quantity) || form.planned_quantity < 1 || form.planned_quantity > 1000) return '调拨数量必须为 1–1000 的整数'
  if (form.planned_quantity > routeLimit.value) return '调拨数量超过路线人员或车辆能力'
  if (!eligible.value.length) return '没有可承接该数量的执行人员'
  if (!form.reason.trim()) return '请填写创建原因'
  return ''
})

watch(eligible, () => { if (!selectedOperator.value) form.assignee_id = '' })
watch(() => form.source_site_id, () => {
  if (!availableTargets.value.some((site) => String(siteId(site)) === form.target_site_id)) {
    form.target_site_id = String(siteId(availableTargets.value[0] || { id: '' }))
  }
})

async function loadOptions(initialize: boolean) {
  const serial = ++optionsSerial
  loading.value = true
  try {
    const available = await api.manualWorkorderOptions()
    if (serial !== optionsSerial) return
    options.value = available
    if (!initialize) return
    const requested = Number(props.prefill?.planned_quantity)
    form.planned_quantity = Number.isInteger(requested) && requested > 0 ? Math.min(1000, requested) : 5
    form.reason = props.prefill?.reason?.trim() || '人工调度下发单车调拨任务'
    const matching = openRoutes.value.filter((route) => (!props.prefill?.source_site_id || props.prefill.source_site_id === String(route.source_site_id)) && (!props.prefill?.target_site_id || props.prefill.target_site_id === String(route.target_site_id)))
    const feasible = matching.find((route) => {
      const source = available.sites.find((site) => siteId(site) === route.source_site_id)
      const target = available.sites.find((site) => siteId(site) === route.target_site_id)
      return source && target && (inventoryOf(source) ?? 0) - form.planned_quantity >= (optionalNumber(source.safety_stock) ?? 0)
        && (inventoryOf(target) ?? Infinity) + form.planned_quantity <= (optionalNumber(target.capacity) ?? 0)
        && form.planned_quantity <= Math.min(Number(route.personnel_capacity), Number(route.vehicle_capacity))
    })
    const route = feasible || matching[0]
    form.source_site_id = props.prefill?.source_site_id || String(route?.source_site_id || '')
    form.target_site_id = props.prefill?.target_site_id || String(route?.target_site_id || '')
    form.assignee_id = ''
  } catch (reason) {
    if (serial === optionsSerial) error.value = errorText(reason)
  } finally {
    if (serial === optionsSerial) loading.value = false
  }
}

watch(() => props.modelValue, (open) => {
  if (!open) { optionsSerial += 1; return }
  error.value = ''
  created.value = null
  void loadOptions(!retryKey)
})

async function submit(assign: boolean) {
  if (busy.value || loading.value || (assign && !selectedOperator.value) || (created.value ? !assign : Boolean(createBlock.value) && !retryKey)) return
  error.value = ''
  busy.value = true
  try {
    if (!created.value) {
      const body = { source_site_id: form.source_site_id, target_site_id: form.target_site_id, planned_quantity: form.planned_quantity, reason: form.reason.trim() }
      const fingerprint = JSON.stringify(body)
      if (retryFingerprint !== fingerprint || !retryKey) retryKey = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('')
      retryFingerprint = fingerprint
      created.value = (await api.createManualWorkorder({ ...body, request_key: retryKey })).workorder
      retryKey = ''
      uncertain.value = false
    }
    let finalOrder = created.value
    if (assign) {
      const orderId = finalOrder.id
      try {
        finalOrder = (await api.assignWorkorder(orderId, form.assignee_id)).workorder
      } catch (reason) {
        const persisted = (await api.workorders().catch(() => [])).find((order) => order.id === orderId)
        if (persisted?.status !== 'PENDING_ACCEPTANCE' || String(persisted.assignee_id) !== form.assignee_id) throw reason
        finalOrder = persisted
      }
    }
    emit('saved', finalOrder)
    ElMessage.success(assign ? '工单已派发，等待接单' : '工单已创建，等待派发')
    emit('update:modelValue', false)
  } catch (reason) {
    if (!created.value) {
      uncertain.value = !(reason instanceof ApiError) || reason.status === 0 || reason.status >= 500
      if (!uncertain.value) retryKey = ''
    }
    error.value = created.value ? `派发未确认：${errorText(reason)}。可重试同一工单。` : uncertain.value ? `${errorText(reason)}（创建未确认，使用原请求重试，不会重复创建）` : errorText(reason)
    if (created.value) {
      emit('saved', created.value)
      void loadOptions(false)
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-dialog :model-value="modelValue" :title="created ? '工单已创建，待派发' : '手动创建工单'" width="min(560px, 96vw)" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @update:model-value="emit('update:modelValue', $event)" @closed="emit('closed')">
    <div v-if="error" class="error-banner manual-error" role="alert"><AlertCircle /><span>{{ error }}</span></div>
    <el-form v-loading="loading" :aria-busy="loading || busy" label-position="top" @submit.prevent>
      <div class="form-two"><el-form-item label="调出站点" required><el-select v-model="form.source_site_id" filterable :disabled="busy || Boolean(created) || uncertain"><el-option v-for="site in options.sites" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select></el-form-item><el-form-item label="调入站点" required><el-select v-model="form.target_site_id" :disabled="busy || Boolean(created) || uncertain"><el-option v-for="site in availableTargets" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select></el-form-item></div>
      <div class="form-two"><el-form-item label="调拨数量（辆）" required><el-input-number v-model="form.planned_quantity" :min="1" :max="1000" :step="1" step-strictly :disabled="busy || Boolean(created) || uncertain" /></el-form-item><el-form-item label="执行人员（派发时必选）"><OperatorPicker v-model="form.assignee_id" :operators="options.operators" :quantity="form.planned_quantity" :disabled="busy" :loading="loading" /></el-form-item></div>
      <el-form-item label="调拨原因" required><el-input v-model="form.reason" type="textarea" :rows="2" maxlength="500" show-word-limit :disabled="busy || Boolean(created) || uncertain" /></el-form-item>
      <div class="manual-note" aria-live="polite"><strong v-if="created">工单编号 {{ shortReference(created.id) }} · 已创建，待派发</strong><strong v-else-if="!loading && createBlock">{{ createBlock }}</strong><strong v-else-if="selectedRoute">开放路线 {{ shortReference(selectedRoute.id) }} · 计划 {{ form.planned_quantity }} 辆 · 路线能力 {{ Number.isFinite(routeLimit) ? `${routeLimit} 辆` : '未测量' }}</strong><p>库存只在独立验收后更新。</p></div>
      <AiAdvicePanel v-if="modelValue && !created && form.source_site_id && form.target_site_id && Number.isInteger(form.planned_quantity) && form.planned_quantity > 0"
        scope="plan" :item-id="form.source_site_id" :target-id="form.target_site_id" :quantity="form.planned_quantity" title="AI 调拨方案复核" />
    </el-form>
    <template #footer><button class="btn" :disabled="busy" @click="emit('update:modelValue', false)">{{ created || uncertain ? '关闭' : '取消' }}</button><button v-if="created" class="btn" :disabled="busy" @click="emit('open-order', created); emit('update:modelValue', false)">查看工单</button><button v-else class="btn" :disabled="busy || loading || (!uncertain && Boolean(createBlock))" @click="submit(false)">{{ uncertain ? '确认同一创建请求' : '仅创建待派发' }}</button><button class="btn btn-primary" :disabled="busy || loading || !selectedOperator || (!created && !uncertain && Boolean(createBlock))" @click="submit(true)"><Send />{{ busy ? '正在提交…' : created ? '重试派发' : '创建并派发' }}</button></template>
  </el-dialog>
</template>

<style scoped>
.form-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.form-two :deep(.el-select), .form-two :deep(.el-input-number) { width: 100%; }
.manual-error { margin-bottom: 14px; }
.manual-note { padding: 10px 12px; color: var(--text-soft); font-size: 12px; line-height: 1.65; background: var(--surface-soft); border-left: 2px solid var(--accent); overflow-wrap: anywhere; }
@media (max-width: 600px) { .form-two { grid-template-columns: 1fr; gap: 0; } }
</style>
