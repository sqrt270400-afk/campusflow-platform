<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { AlertCircle, Check, CheckCircle2, ChevronRight, CircleSlash2, ClipboardCheck, FileCheck2, Play, Send, UserPlus, X } from 'lucide-vue-next'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { WorkOrder, Site } from '@/types'
import type { ManualWorkorderOptions } from '@/types/demo'
import { shortReference, asRecord, asText, canonicalWorkorderStatus, errorText, firstValue, formatDate, formatQuantity, orderSiteId, siteLabelById, sourceOf, workorderStates, workorderStatusLabel, workorderTitle } from '@/utils/domain'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'
import OperatorPicker from '@/components/OperatorPicker.vue'
import WorkorderEvidenceList from '@/components/WorkorderEvidenceList.vue'
import { useResponsiveDrawerSize } from '@/utils/useResponsiveDrawerSize'
import { encodeEvidencePhoto, photoGridSize, readEvidencePhoto, type EvidencePhoto } from '@/utils/evidencePhotos'

const props = withDefaults(defineProps<{
  orders: WorkOrder[]
  sites?: Site[]
  loading?: boolean
  error?: string
  myTasks?: boolean
  compact?: boolean
  receiptId?: string
}>(), { sites: () => [], loading: false, error: '', myTasks: false, compact: false })

const emit = defineEmits<{ refresh: [] }>()
const auth = useAuthStore()
const selectedId = ref('')
const selected = computed(() => scopedOrders.value.find((order) => String(order.id) === selectedId.value))
const detailOpen = ref(false)
const drawerSize = useResponsiveDrawerSize(480)
const action = ref<'assign' | 'reject' | 'return' | 'submit' | 'acceptance' | 'cancel' | 'review' | 'revise' | 'correction' | null>(null)
const actionOrder = ref<WorkOrder | null>(null)
const actionError = ref('')
const busy = ref(false)
const acceptBusy = ref('')
const form = reactive({ assignee_id: '', reason: '', actual_quantity: 0, note: '', evidence: [''], approved: true, correction_site_id: '', new_quantity: 0 })
const evidencePhotos = ref<EvidencePhoto[]>([])
const photosReviewed = ref(false)
const photoError = ref('')
const readingPhotos = ref(false)
let photoSerial = 0
const statusFilter = ref('ALL')
const prioritizeExpiring = ref(false)
const expiryNoticeHours = 72
const assignOptions = ref<ManualWorkorderOptions | null>(null)
const optionsLoading = ref(false)
let optionSerial = 0
let queuedAction: (() => void) | undefined
const assignQuantity = computed(() => Number(firstValue(actionOrder.value || {}, ['planned_quantity', 'quantity', 'suggested_quantity']) ?? 0))
const eligibleOperator = computed(() => assignOptions.value?.operators.find((operator) => String(operator.id) === form.assignee_id && operator.capacity >= assignQuantity.value))
const reviewedSubmission = computed(() => latestSubmission(actionOrder.value))
const expiredReviewPhotos = computed(() => (photoExpiry(reviewedSubmission.value) ?? Infinity) <= Date.now())
const selectedSubmissions = computed(() => Array.isArray(selected.value?.submissions) ? selected.value.submissions.map(asRecord) : [])

function latestSubmission(order: WorkOrder | null) {
  return asRecord(Array.isArray(order?.submissions) ? order.submissions.at(-1) : null)
}

function photoExpiry(submission: Record<string, unknown>) {
  const evidence = Array.isArray(submission.evidence) ? submission.evidence : []
  const dates = evidence.map(asRecord)
    .filter((item) => item.attachment_id && typeof item.expires_at === 'string')
    .map((item) => Date.parse(String(item.expires_at)))
    .filter(Number.isFinite)
  return dates.length ? Math.max(...dates) : null
}

function canViewPhotos(submission: Record<string, unknown>) {
  return auth.role === 'ACC' || auth.role === 'DISP' || (auth.role === 'OPS' && submission.submitted_by === auth.user?.id)
}

watch(action, (value) => {
  if (value === 'submit') return
  photoSerial++
  evidencePhotos.value = []
  photosReviewed.value = false
  photoError.value = ''
  readingPhotos.value = false
})

const scopedOrders = computed(() => {
  if (!props.myTasks || auth.role !== 'OPS') return props.orders
  return props.orders.filter((order) => {
    const assignee = firstValue(order, ['assignee_id', 'operator_id', 'assigned_to'])
    if (assignee === undefined || assignee === null || assignee === '') return false
    return String(assignee) === String(auth.user?.id)
  })
})
const queuedExpiries = computed(() => new Map(scopedOrders.value
  .filter((order) => canonicalWorkorderStatus(order) === 'PENDING_VERIFICATION')
  .map((order) => [order.id, photoExpiry(latestSubmission(order))] as const)))
const columns = computed(() => workorderStates.map((state) => {
  const orders = scopedOrders.value.filter((order) => canonicalWorkorderStatus(order) === state.key)
  if (state.key === 'PENDING_VERIFICATION' && auth.role === 'ACC' && prioritizeExpiring.value) {
    orders.sort((left, right) => (queuedExpiries.value.get(left.id) ?? Infinity) - (queuedExpiries.value.get(right.id) ?? Infinity) || 0)
  }
  return { ...state, orders }
}))
const expiryNotices = computed(() => {
  if (auth.role !== 'ACC') return new Map()
  const now = Date.now()
  const notices = new Map<string | number, string>()
  for (const [id, expires] of queuedExpiries.value) {
    if (expires === null) continue
    const hours = Math.ceil((expires - now) / 3_600_000)
    if (hours <= 0) notices.set(id, '照片已过期，需退回补拍')
    else if (hours <= expiryNoticeHours) notices.set(id, `照片将在 ${hours} 小时内到期`)
  }
  return notices
})
const visibleColumns = computed(() => columns.value.filter((column) => column.orders.length && (statusFilter.value === 'ALL' || statusFilter.value === column.key)))
const unknownOrders = computed(() => scopedOrders.value.filter((order) => !workorderStates.some((state) => state.key === canonicalWorkorderStatus(order))))
const dialogTitle = computed(() => ({
  assign: '派发工单',
  reject: '拒单并退回',
  return: '无法执行并退回重派',
  submit: '提交执行结果',
  acceptance: '独立验收',
  cancel: '取消工单',
  review: '人工审核工单',
  revise: '修订重提工单',
  correction: '完成后关联库存更正',
}[action.value || 'assign']))

function openDetail(order: WorkOrder) {
  selectedId.value = String(order.id)
  detailOpen.value = true
}

watch(() => [props.receiptId, scopedOrders.value] as const, ([id, orders], previous) => {
  if (selectedId.value && !selected.value) detailOpen.value = false
  if (!id || (previous?.[0] === id && previous[1].some((order) => String(order.id) === id))) return
  const order = orders.find((item) => String(item.id) === id)
  if (order) openDetail(order)
}, { immediate: true })

function can(order: WorkOrder, name: string) {
  if (String(order.id).toUpperCase().startsWith('WO-DEMO-')) return false
  const status = canonicalWorkorderStatus(order)
  if (name === 'assign') return auth.role === 'DISP' && status === 'PENDING_ASSIGNMENT'
  if (name === 'accept' || name === 'reject') return auth.role === 'OPS' && status === 'PENDING_ACCEPTANCE'
  if (name === 'submit') return auth.role === 'OPS' && status === 'IN_PROGRESS'
  if (name === 'return') return auth.role === 'OPS' && status === 'IN_PROGRESS'
  if (name === 'acceptance') return auth.role === 'ACC' && status === 'PENDING_VERIFICATION'
  if (name === 'review') return auth.role === 'DISP' && status === 'PENDING_REVIEW'
  if (name === 'revise') return auth.role === 'DISP' && status === 'REJECTED'
  if (name === 'correction') return auth.role === 'DISP' && status === 'COMPLETED' && order.workorder_type === 'BIKE_TRANSFER'
  if (name === 'cancel') return auth.role === 'DISP' && workorderStates.some((state) => state.key === status) && !['COMPLETED', 'CANCELLED', 'REJECTED'].includes(status)
  return false
}

function openAction(order: WorkOrder, name: typeof action.value) {
  if (detailOpen.value) {
    queuedAction = () => openAction(order, name)
    detailOpen.value = false
    return
  }
  actionOrder.value = order
  action.value = name
  actionError.value = ''
  form.assignee_id = ''
  form.reason = ''
  form.actual_quantity = Number(firstValue(order, ['quantity', 'planned_quantity']) || 0)
  form.note = ''
  form.evidence = ['']
  form.approved = name !== 'acceptance' || !expiredReviewPhotos.value
  form.correction_site_id = String(firstValue(order, ['source_site_id']) || '')
  form.new_quantity = Number(firstValue(order, ['actual_quantity', 'quantity', 'planned_quantity']) || 0)
  if (name === 'assign') void loadOperators()
}

function openQueuedAction() {
  const next = queuedAction
  queuedAction = undefined
  next?.()
}

async function loadOperators() {
  const serial = ++optionSerial
  optionsLoading.value = true
  try {
    const options = await api.manualWorkorderOptions()
    if (serial !== optionSerial || action.value !== 'assign') return
    assignOptions.value = options
    if (!eligibleOperator.value) form.assignee_id = ''
  } catch (reason) {
    if (serial === optionSerial && action.value === 'assign') actionError.value = errorText(reason)
  } finally {
    if (serial === optionSerial) optionsLoading.value = false
  }
}

async function accept(order: WorkOrder) {
  if (acceptBusy.value) return
  acceptBusy.value = String(order.id)
  try {
    await ElMessageBox.confirm(`确认接收「${workorderTitle(order)}」？接单后进入执行中。`, '接单确认', { confirmButtonText: '确认接单', cancelButtonText: '返回', type: 'info' })
  } catch {
    acceptBusy.value = ''
    return
  }
  try {
    await api.acceptWorkorder(order.id)
    ElMessage.success('接单成功')
    emit('refresh')
  } catch (reason) {
    ElMessage.error(errorText(reason))
  } finally {
    acceptBusy.value = ''
  }
}

function validate() {
  if (action.value === 'assign' && !eligibleOperator.value) return '请选择满足数量要求的执行人员'
  if (['reject', 'return', 'cancel', 'review', 'revise', 'correction'].includes(action.value || '') && !form.reason.trim()) return '请填写原因'
  if (action.value === 'acceptance' && !form.reason.trim()) return '请填写验收结论说明'
  if (action.value === 'acceptance' && form.approved && expiredReviewPhotos.value) return '凭证照片已过期，请退回补拍'
  if (action.value === 'correction' && (!form.correction_site_id || !Number.isInteger(form.new_quantity) || form.new_quantity < 0)) return '请选择原工单站点并输入非负整数更正库存'
  if (action.value === 'submit') {
    if (!Number.isInteger(form.actual_quantity) || form.actual_quantity < 0) return '实际数量必须为非负整数'
    if (!form.note.trim()) return '请填写执行说明'
    if (readingPhotos.value) return '请等待照片读取完成'
    if (!evidencePhotos.value.length && !form.evidence.some((item) => item.trim())) return '请添加凭证照片或凭证名称'
    if (evidencePhotos.value.length && !photosReviewed.value) return '请检查照片遮挡后勾选确认'
  }
  return ''
}

async function submitAction() {
  if (busy.value || !actionOrder.value || !action.value) return
  actionError.value = validate()
  if (actionError.value) return
  busy.value = true
  const id = actionOrder.value.id
  try {
    if (action.value === 'assign') await api.assignWorkorder(id, form.assignee_id.trim())
    if (action.value === 'reject') await api.rejectWorkorder(id, form.reason.trim())
    if (action.value === 'return') await api.returnWorkorder(id, form.reason.trim())
    if (action.value === 'review') await api.reviewWorkorder(id, form.approved ? 'APPROVE' : 'REJECT', form.reason.trim())
    if (action.value === 'revise') await api.reviseWorkorder(id, form.reason.trim())
    if (action.value === 'correction') await api.correctWorkorder(id, { site_id: form.correction_site_id, new_quantity: form.new_quantity, reason: form.reason.trim() })
    if (action.value === 'submit') await api.submitWorkorder(id, {
      actual_quantity: form.actual_quantity,
      note: form.note.trim(),
      evidence: form.evidence.filter((item) => item.trim()).map((name) => ({ name: name.trim() })),
      attachments: await Promise.all(evidencePhotos.value.map(encodeEvidencePhoto)),
      attachments_reviewed: photosReviewed.value,
    })
    if (action.value === 'acceptance') await api.acceptWorkorderResult(id, { approved: form.approved, reason: form.reason.trim(), submissionId: typeof reviewedSubmission.value.id === 'string' ? reviewedSubmission.value.id : undefined })
    if (action.value === 'cancel') await api.cancelWorkorder(id, form.reason.trim())
    ElMessage.success('后端已受理该操作')
    action.value = null
    detailOpen.value = false
    emit('refresh')
  } catch (reason) {
    actionError.value = errorText(reason)
    if (action.value === 'assign') void loadOperators()
  } finally {
    busy.value = false
  }
}

function addEvidence() {
  form.evidence.push('')
}

async function selectPhotos(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length || readingPhotos.value || busy.value) return
  photoError.value = ''
  if (evidencePhotos.value.length + files.length > 3 ||
      files.some((file) => !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 2 * 1024 * 1024)) {
    photoError.value = '最多添加 3 张 JPG、PNG 或 WebP 图片，每张不超过 2 MiB。'
    return
  }
  const serial = ++photoSerial
  readingPhotos.value = true
  try {
    const photos = await Promise.all(files.map((file, index) => readEvidencePhoto(file, serial * 3 + index)))
    if (serial !== photoSerial || action.value !== 'submit') return
    evidencePhotos.value.push(...photos)
    photosReviewed.value = false
  } catch (reason) {
    if (serial === photoSerial) photoError.value = errorText(reason)
  } finally {
    if (serial === photoSerial) readingPhotos.value = false
  }
}

function toggleMask(photo: EvidencePhoto, cell: number) {
  const index = photo.masks.indexOf(cell)
  if (index === -1) photo.masks.push(cell)
  else photo.masks.splice(index, 1)
  photosReviewed.value = false
}

function removePhoto(id: number) {
  evidencePhotos.value = evidencePhotos.value.filter((photo) => photo.id !== id)
  photosReviewed.value = false
}

function statusMeta(order: WorkOrder) {
  return workorderStates.find((state) => state.key === canonicalWorkorderStatus(order))
}
</script>

<template>
  <div class="workorder-board" :class="{ compact }">
    <div class="board-controls">
      <label for="order-status-filter">工单状态</label>
      <select id="order-status-filter" v-model="statusFilter"><option value="ALL">全部状态 · {{ scopedOrders.length }}</option><option v-for="column in columns" :key="column.key" :value="column.key">{{ column.label }} · {{ column.orders.length }}</option></select>
      <label v-if="auth.role === 'ACC' && queuedExpiries.size && ['ALL', 'PENDING_VERIFICATION'].includes(statusFilter)" class="board-expiry-sort">
        <input v-model="prioritizeExpiring" type="checkbox" />待验收按照片到期排序
      </label>
    </div>
    <DataState :loading="loading && !scopedOrders.length" :error="error" :empty="!scopedOrders.length" empty-title="当前没有工单" :empty-text="myTasks ? '暂无分配给你的工单。' : '当前运行域暂无 工单。'" @retry="emit('refresh')">
      <div v-if="unknownOrders.length && statusFilter === 'ALL'" class="warning-banner unknown-warning"><AlertCircle /><span>存在未识别的工单状态，只能查看。</span><button v-for="order in unknownOrders" :key="order.id" class="btn btn-sm" @click="openDetail(order)">{{ shortReference(order.id) }}</button></div>
      <p v-if="!visibleColumns.length && statusFilter !== 'ALL'" class="column-empty">该状态暂无工单</p>
      <TransitionGroup name="order-shift" tag="div" class="oa-board">
        <section v-for="column in visibleColumns" :key="column.key" class="oa-column">
          <header><span><i :class="`tone-${column.tone}`" />{{ column.label }}</span><strong>{{ column.orders.length.toString().padStart(2, '0') }}</strong></header>
          <div class="oa-column-body">
            <article v-for="order in column.orders" :key="String(order.id)" :data-order-id="order.id" class="order-card">
              <div class="order-card-top"><span class="order-id">工单编号 {{ shortReference(order.id) }}</span><SourceTag :source="sourceOf(order)" compact /></div>
              <h3><button type="button" class="order-detail-link" :aria-label="`查看工单 ${workorderTitle(order)}`" @click="openDetail(order)">{{ workorderTitle(order) }}</button></h3>
              <div class="order-route"><span>{{ siteLabelById(sites, orderSiteId(order, 'source')) }}</span><ChevronRight /><span>{{ siteLabelById(sites, orderSiteId(order, 'target')) }}</span></div>
              <div class="order-quantity"><strong>{{ firstValue(order, ['actual_quantity', 'quantity', 'planned_quantity']) ?? '—' }}</strong><span>辆 · {{ order.actual_quantity != null ? '实际数量' : '计划数量' }}</span></div>
              <div class="order-meta"><span>{{ asText(firstValue(order, ['assignee_name', 'assignee', 'operator_name', 'assignee_id', 'assigned_to']), '待分配') }}</span><time>{{ formatDate(order.updated_at || order.created_at) }}</time></div>
              <p v-if="expiryNotices.has(order.id)" class="order-expiry"><AlertCircle aria-hidden="true" />{{ expiryNotices.get(order.id) }}</p>
              <div class="order-actions" @click.stop>
                <button v-if="can(order, 'review')" class="btn btn-sm btn-primary" @click="openAction(order, 'review')"><Check />审核</button>
                <button v-if="can(order, 'revise')" class="btn btn-sm" @click="openAction(order, 'revise')"><Send />修订重提</button>
                <button v-if="can(order, 'assign')" class="btn btn-sm btn-primary" @click="openAction(order, 'assign')"><UserPlus />派发</button>
                <button v-if="can(order, 'accept')" class="btn btn-sm btn-primary" :disabled="acceptBusy === String(order.id)" @click="accept(order)"><Play />{{ acceptBusy === String(order.id) ? '处理中' : '接单' }}</button>
                <button v-if="can(order, 'reject')" class="btn btn-sm" @click="openAction(order, 'reject')"><CircleSlash2 />拒单</button>
                <button v-if="can(order, 'submit')" class="btn btn-sm btn-primary" @click="openAction(order, 'submit')"><Send />提交结果</button>
                <button v-if="can(order, 'return')" class="btn btn-sm" @click="openAction(order, 'return')"><CircleSlash2 />退回重派</button>
                <button v-if="can(order, 'acceptance')" class="btn btn-sm btn-primary" @click="openAction(order, 'acceptance')"><ClipboardCheck />验收</button>
                <button v-if="can(order, 'correction')" class="btn btn-sm" @click="openAction(order, 'correction')"><FileCheck2 />关联更正</button>
                <button v-if="can(order, 'cancel')" class="btn btn-sm btn-ghost" @click="openAction(order, 'cancel')"><X />取消</button>
              </div>
            </article>
          </div>
        </section>
      </TransitionGroup>
    </DataState>

    <el-drawer v-model="detailOpen" title="工单执行档案" :size="drawerSize" @closed="openQueuedAction">
      <template v-if="selected">
        <div class="detail-heading"><div><span class="section-label">工单编号 {{ shortReference(selected.id) }}</span><h2>{{ workorderTitle(selected) }}</h2></div><StatusBadge :label="workorderStatusLabel(selected)" :tone="statusMeta(selected)?.tone || 'muted'" /></div>
        <div class="detail-source"><SourceTag :source="sourceOf(selected)" /><span>内部工单</span></div>
        <div class="data-grid detail-grid">
          <div v-for="side in (['source', 'target'] as const)" :key="side" class="data-cell"><div class="data-label">{{ side === 'source' ? '调出站点' : '调入站点' }}</div><div class="data-value"><RouterLink v-if="orderSiteId(selected, side)" class="site-timeline-link" :to="{ path: '/dashboard', query: { site: String(orderSiteId(selected, side)) } }">{{ siteLabelById(sites, orderSiteId(selected, side)) }}</RouterLink><span v-else>—</span></div></div>
          <div class="data-cell"><div class="data-label">计划数量</div><div class="data-value">{{ formatQuantity(firstValue(selected, ['quantity', 'planned_quantity'])) }}</div></div>
          <div class="data-cell"><div class="data-label">实际数量</div><div class="data-value">{{ formatQuantity(selected.actual_quantity) }}</div></div>
          <div class="data-cell"><div class="data-label">执行人员</div><div class="data-value">{{ asText(firstValue(selected, ['assignee_name', 'assignee', 'operator_name', 'assignee_id'])) }}</div></div>
          <div class="data-cell"><div class="data-label">关联编号</div><div class="data-value">{{ asText(firstValue(selected, ['correlation_id', 'suggestion_id', 'risk_event_id'])) }}</div></div>
        </div>
        <div class="detail-timeline"><div><i /><span>创建时间</span><strong>{{ formatDate(selected.created_at) }}</strong></div><div><i /><span>最后更新</span><strong>{{ formatDate(selected.updated_at) }}</strong></div></div>
        <div v-if="auth.role === 'RO'" class="info-banner"><CheckCircle2 /><span>当前为只读角色，服务端将拒绝全部写操作。</span></div>
        <div class="drawer-actions">
          <button v-if="can(selected, 'review')" class="btn btn-primary" @click="openAction(selected, 'review')"><Check />人工审核</button>
          <button v-if="can(selected, 'revise')" class="btn" @click="openAction(selected, 'revise')"><Send />修订重提</button>
          <button v-if="can(selected, 'assign')" class="btn" @click="openAction(selected, 'assign')"><UserPlus />派发</button>
          <button v-if="can(selected, 'accept')" class="btn btn-primary" @click="accept(selected)"><Play />接单</button>
          <button v-if="can(selected, 'reject')" class="btn" @click="openAction(selected, 'reject')"><CircleSlash2 />拒单</button>
          <button v-if="can(selected, 'submit')" class="btn btn-primary" @click="openAction(selected, 'submit')"><Send />提交执行结果</button>
          <button v-if="can(selected, 'return')" class="btn" @click="openAction(selected, 'return')"><CircleSlash2 />退回重派</button>
          <button v-if="can(selected, 'acceptance')" class="btn btn-primary" @click="openAction(selected, 'acceptance')"><ClipboardCheck />独立验收</button>
          <button v-if="can(selected, 'correction')" class="btn" @click="openAction(selected, 'correction')"><FileCheck2 />关联库存更正</button>
          <button v-if="can(selected, 'cancel')" class="btn btn-danger" @click="openAction(selected, 'cancel')"><X />取消工单</button>
        </div>
        <div class="detail-records">
          <AiAdvicePanel v-if="!String(selected.id).startsWith('WO-DEMO-')" scope="workorder" :item-id="String(selected.id)" title="AI 工单检查" />
          <JsonBlock title="状态历史" :value="firstValue(selected, ['history', 'status_history', 'transitions']) || []" />
          <section v-if="selectedSubmissions.length" class="submission-history" aria-label="提交与凭证">
            <h3>提交与凭证</h3>
            <article v-for="submission in selectedSubmissions" :key="asText(submission.id)">
              <h4>版本 {{ submission.version }} · {{ formatQuantity(submission.actual_quantity) }}</h4>
              <p>{{ formatDate(submission.created_at) }} · {{ submission.submitted_by }}</p>
              <p>{{ submission.note }}</p>
              <WorkorderEvidenceList :order-id="selected.id" :evidence="submission.evidence" :can-view-photos="canViewPhotos(submission)" />
            </article>
          </section>
          <JsonBlock title="验收记录" :value="firstValue(selected, ['acceptances', 'acceptance', 'acceptance_event', 'acceptance_history']) || []" />
          <JsonBlock v-if="selected.bus_assessment" title="独立巴士评估" :value="selected.bus_assessment" />
          <JsonBlock title="修订版本" :value="selected.revisions || []" />
          <JsonBlock title="关联更正" :value="selected.corrections || []" />
          <JsonBlock title="完整工单快照" :value="selected" />
        </div>
      </template>
    </el-drawer>

    <el-dialog :model-value="Boolean(action)" :title="dialogTitle" class="workorder-action-dialog" width="min(500px, 96vw)" top="5vh" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @update:model-value="(open: boolean) => { if (!open) action = null }">
      <template v-if="actionOrder">
        <div class="action-order"><span>工单编号 {{ shortReference(actionOrder.id) }}</span><strong>{{ workorderTitle(actionOrder) }}</strong><StatusBadge :label="workorderStatusLabel(actionOrder)" :tone="statusMeta(actionOrder)?.tone || 'muted'" /></div>
        <div v-if="actionError" class="error-banner action-error" role="alert"><AlertCircle /><span>{{ actionError }}</span><button v-if="action === 'assign'" type="button" class="btn btn-sm" @click="loadOperators">刷新人员</button></div>
        <el-form label-position="top" @submit.prevent="submitAction">
          <template v-if="action === 'assign'"><p class="assign-summary">{{ siteLabelById(sites, orderSiteId(actionOrder, 'source')) }} → {{ siteLabelById(sites, orderSiteId(actionOrder, 'target')) }} · {{ assignQuantity }} 辆<span v-if="actionOrder.route_id"> · 路线 {{ actionOrder.route_id }}</span></p><el-form-item label="执行人员" required><OperatorPicker v-model="form.assignee_id" :operators="assignOptions?.operators || []" :quantity="assignQuantity" :loading="optionsLoading" :disabled="busy" /></el-form-item></template>
          <el-form-item v-if="['reject', 'return', 'cancel', 'revise'].includes(action || '')" :label="action === 'reject' ? '拒单原因' : action === 'return' ? '退回重派原因' : action === 'revise' ? '修订说明' : '取消原因'" required><el-input v-model="form.reason" type="textarea" :rows="3" placeholder="说明原因，服务端将保留状态历史" /></el-form-item>
          <template v-if="action === 'review'">
            <el-form-item label="审核结论" required><div class="segmented"><button type="button" :class="{ active: form.approved }" @click="form.approved = true"><Check />审核通过</button><button type="button" :class="{ active: !form.approved }" @click="form.approved = false"><X />驳回</button></div></el-form-item>
            <el-form-item label="审核说明" required><el-input v-model="form.reason" type="textarea" :rows="3" placeholder="记录审核依据；驳回后可修订重提" /></el-form-item>
          </template>
          <template v-if="action === 'correction'">
            <div class="warning-banner acceptance-warning"><AlertCircle /><span>该操作只追加独立库存更正，不重开已完成工单，也不反向重放原验收。</span></div>
            <el-form-item label="原工单站点" required><el-select v-model="form.correction_site_id"><el-option v-if="actionOrder.source_site_id" label="调出站点" :value="String(actionOrder.source_site_id)" /><el-option v-if="actionOrder.target_site_id" label="调入站点" :value="String(actionOrder.target_site_id)" /></el-select></el-form-item>
            <el-form-item label="更正后运营库存（辆）" required><el-input-number v-model="form.new_quantity" :min="0" :step="1" step-strictly /></el-form-item>
            <el-form-item label="差异依据与更正原因" required><el-input v-model="form.reason" type="textarea" :rows="3" placeholder="记录盘点依据、原验收引用和差异原因" /></el-form-item>
          </template>
          <template v-if="action === 'submit'">
            <el-form-item label="实际完成数量（辆）" required><el-input-number v-model="form.actual_quantity" :min="0" :step="1" step-strictly /></el-form-item>
            <el-form-item label="执行说明" required><el-input v-model="form.note" type="textarea" :rows="3" placeholder="说明现场执行结果与差异" /></el-form-item>
            <fieldset class="photo-fields">
              <legend>完成凭证</legend>
              <label class="photo-label" for="workorder-evidence-photos">选择凭证照片</label>
              <input id="workorder-evidence-photos" type="file" accept="image/jpeg,image/png,image/webp" multiple :disabled="busy || readingPhotos"
                :aria-invalid="Boolean(photoError)" :aria-describedby="photoError ? 'workorder-photo-help workorder-photo-error' : 'workorder-photo-help'" @change="selectPhotos" />
              <p id="workorder-photo-help">最多 3 张，每张 2 MiB。照片在提交后留存 30 天。</p>
              <p v-if="readingPhotos" role="status">正在读取照片…</p>
              <p v-if="photoError" id="workorder-photo-error" role="alert">{{ photoError }}</p>
              <div v-for="photo in evidencePhotos" :key="photo.id" class="photo-entry">
                <div class="photo-entry-row">
                  <strong>{{ photo.name }}</strong>
                  <button type="button" class="btn btn-sm" :disabled="busy" :aria-label="`移除照片 ${photo.name}`" @click="removePhoto(photo.id)">移除</button>
                </div>
                <details>
                  <summary>预览并遮挡敏感信息<span v-if="photo.masks.length">（{{ photo.masks.length }} 格）</span></summary>
                  <p>选择要遮挡的区块，再次选择可撤销。提交时遮挡会写入图片。</p>
                  <div class="photo-preview">
                    <img :src="photo.preview" :alt="`待提交照片 ${photo.name}`" />
                    <div class="photo-grid" :style="{ gridTemplateColumns: `repeat(${photoGridSize}, 1fr)` }">
                      <button v-for="cell in photoGridSize ** 2" :key="cell" type="button" :disabled="busy" :aria-pressed="photo.masks.includes(cell - 1)"
                        :aria-label="`遮挡第 ${Math.ceil(cell / photoGridSize)} 行第 ${(cell - 1) % photoGridSize + 1} 列`" @click="toggleMask(photo, cell - 1)" />
                    </div>
                  </div>
                </details>
              </div>
              <label v-if="evidencePhotos.length" class="photo-confirm">
                <input v-model="photosReviewed" type="checkbox" :disabled="busy" />
                已检查照片并遮挡其中的敏感信息
              </label>
              <details>
                <summary>仅登记凭证名称</summary>
                <div class="evidence-fields"><div v-for="(_, index) in form.evidence" :key="index"><el-input v-model="form.evidence[index]" :aria-label="`凭证名称 ${index + 1}`" placeholder="例如：completion-photo-01.jpg" maxlength="200" /><button v-if="form.evidence.length > 1" type="button" class="icon-btn" :aria-label="`移除凭证名称 ${index + 1}`" @click="form.evidence.splice(index, 1)"><X /></button></div><button v-if="form.evidence.length < 20" type="button" class="btn btn-sm" @click="addEvidence"><FileCheck2 />添加凭证名称</button></div>
              </details>
            </fieldset>
          </template>
          <template v-if="action === 'acceptance'">
            <div class="assign-summary">
              <strong>提交版本 {{ reviewedSubmission.version ?? '—' }} · 实际 {{ formatQuantity(reviewedSubmission.actual_quantity) }}</strong>
              <p v-if="reviewedSubmission.note">{{ reviewedSubmission.note }}</p>
              <WorkorderEvidenceList :order-id="actionOrder.id" :evidence="reviewedSubmission.evidence" :can-view-photos="true" />
            </div>
            <AiAdvicePanel scope="workorder" :item-id="String(actionOrder.id)" title="AI 验收检查" />
            <p v-if="expiredReviewPhotos" class="warning-banner acceptance-warning" role="status"><AlertCircle /><span>本次提交的照片已过期。请选择「退回补充」，并填写补拍要求。</span></p>
            <div class="warning-banner acceptance-warning"><AlertCircle /><span>验收通过后，后端应以同一实际数量原子更新调出与调入运营库存。执行人与验收人必须分离，重复验收不得产生第二次库存副作用。</span></div>
            <el-form-item label="验收结论" required><div class="segmented"><button type="button" :aria-pressed="form.approved" :class="{ active: form.approved }" :disabled="expiredReviewPhotos" @click="form.approved = true"><Check />验收通过</button><button type="button" :aria-pressed="!form.approved" :class="{ active: !form.approved }" @click="form.approved = false"><X />退回补充</button></div></el-form-item>
            <el-form-item label="结论说明" required><el-input v-model="form.reason" type="textarea" :rows="3" placeholder="记录凭证复核、库存差异或需补充的材料" /></el-form-item>
          </template>
        </el-form>
      </template>
      <template #footer><button class="btn" :disabled="busy" @click="action = null">返回</button><button class="btn btn-primary" :disabled="busy || (action === 'assign' && (optionsLoading || !eligibleOperator))" @click="submitAction"><Check />{{ busy ? '等待后端响应…' : action === 'assign' ? '确认派发' : '确认提交' }}</button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.unknown-warning { margin-bottom: 12px; }
.board-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 9px; margin-bottom: 12px; color: var(--text-soft); font-size: 13px; }
.board-controls select { min-height: 36px; padding: 4px 10px; color: var(--text); background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); }
.board-expiry-sort { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; cursor: pointer; }
.order-expiry { display: flex; align-items: center; gap: 6px; margin-top: 8px; color: var(--amber); font-size: 12px; }
.order-expiry svg { width: 14px; height: 14px; flex-shrink: 0; }
.oa-board { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 250px), 1fr)); align-items: start; gap: 12px; }
.oa-column { min-width: 0; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.oa-column > header { display: flex; align-items: center; justify-content: space-between; height: 41px; padding: 0 11px; color: var(--text-soft); font-size: 10px; border-bottom: 1px solid var(--line); }
.oa-column > header span { display: flex; align-items: center; gap: 7px; }
.oa-column > header i { width: 5px; height: 5px; background: currentColor; border-radius: 50%; }
.oa-column > header strong { color: var(--muted); font-family: var(--mono); font-size: 9px; font-weight: 500; }
.oa-column-body { display: grid; gap: 8px; padding: 8px; }
.order-card { padding: 11px; background: var(--surface); border: 1px solid var(--line); border-radius: 6px; transition: transform var(--motion-fast) var(--ease-out); }
.order-card:hover { background: #111a24; border-color: var(--line-strong); transform: translateY(-1px); }
.order-card-top { display: flex; align-items: center; justify-content: space-between; gap: 5px; }
.order-id { color: var(--muted); font-family: var(--mono); font-size: 8px; }
.order-card h3 { margin-top: 4px; font-size: 14px; font-weight: 550; line-height: 1.45; }
.order-detail-link { display: block; min-height: 36px; padding: 2px 0; border: 0; background: transparent; text-align: start; cursor: pointer; overflow-wrap: anywhere; }
.order-detail-link:hover { color: var(--accent); text-decoration: underline; }
.order-shift-move, .order-shift-enter-active, .order-shift-leave-active { transition: transform var(--motion-fast) var(--ease-out), opacity var(--motion-fast) var(--ease-out); }
.order-shift-enter-from, .order-shift-leave-to { opacity: 0; transform: translateY(4px); }
.assign-summary { margin-bottom: 12px; color: var(--text-soft); overflow-wrap: anywhere; }
.order-route { display: flex; align-items: center; gap: 4px; margin-top: 9px; color: var(--text-soft); font-size: 9px; }
.order-route span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.order-route svg { flex-shrink: 0; width: 10px; color: var(--muted); }
.order-quantity { display: flex; align-items: baseline; gap: 5px; margin-top: 11px; }
.order-quantity strong { font-family: var(--mono); font-size: 20px; font-weight: 500; }
.order-quantity span { color: var(--muted); font-size: 8px; }
.order-meta { margin-top: 9px; padding-top: 8px; border-top: 1px solid var(--line); }
.order-meta span, .order-meta time { display: block; overflow: hidden; color: var(--muted); font-size: 8px; text-overflow: ellipsis; white-space: nowrap; }
.order-meta time { margin-top: 4px; font-family: var(--mono); font-size: 7px; }
.order-actions { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 9px; }
.order-actions .btn { flex: 1; min-width: fit-content; padding: 0 7px; }
.column-empty { display: flex; flex-direction: column; align-items: center; gap: 7px; padding: 22px 0; color: #3f4e5b; font-size: 9px; }
.column-empty svg { width: 17px; }
.detail-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.detail-heading > div { min-width: 0; overflow-wrap: anywhere; }
.site-timeline-link { color: var(--accent); text-decoration: underline; }
.detail-heading h2 { margin-top: 7px; font-size: 21px; font-weight: 560; }
.detail-source { display: flex; align-items: center; gap: 9px; margin: 14px 0; color: var(--muted); font-size: 9px; }
.detail-grid { grid-template-columns: repeat(2, 1fr); }
.detail-timeline { margin: 16px 0; }
.detail-timeline > div { display: grid; grid-template-columns: 10px 80px 1fr; align-items: center; gap: 5px; padding: 6px 0; font-size: 9px; }
.detail-timeline i { width: 4px; height: 4px; background: var(--accent); border-radius: 50%; }
.detail-timeline span { color: var(--muted); }
.detail-timeline strong { font-family: var(--mono); font-size: 8px; font-weight: 400; }
.drawer-actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 18px 0; }
.detail-records { display: grid; gap: 9px; margin-top: 20px; }
.action-order { display: flex; align-items: center; gap: 9px; margin-bottom: 18px; padding: 10px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 5px; }
.action-order > span { color: var(--muted); font-family: var(--mono); font-size: 9px; }
.action-order > strong { flex: 1; font-size: 11px; font-weight: 500; }
.action-error { margin-bottom: 15px; }
.evidence-fields { display: grid; gap: 8px; width: 100%; }
.evidence-fields > div { display: flex; gap: 7px; width: 100%; }
.photo-fields { display: grid; gap: 8px; min-width: 0; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); }
.photo-fields legend { padding-inline: 5px; color: var(--text); font-weight: 600; }
.photo-fields p { color: var(--text-soft); }
.photo-fields input[type='file'] { max-width: 100%; min-height: 36px; }
.photo-fields summary { padding-block: 6px; cursor: pointer; }
.photo-entry { padding: 8px; border: 1px solid var(--line); border-radius: var(--radius-sm); }
.photo-entry-row, .photo-confirm { display: flex; align-items: center; gap: 8px; overflow-wrap: anywhere; }
.photo-entry-row { justify-content: space-between; }
.photo-confirm { min-height: 44px; cursor: pointer; }
.photo-preview { position: relative; width: 100%; max-width: 320px; margin-top: 8px; }
.photo-preview img { display: block; width: 100%; }
.photo-grid { display: grid; grid-template-rows: repeat(4, 1fr); position: absolute; inset: 0; }
.photo-grid button { min-width: 0; padding: 0; border: 1px dashed #fff; background: transparent; cursor: pointer; }
.photo-grid button[aria-pressed='true'] { background: #171717; }
.photo-grid button:focus-visible { outline: 3px solid var(--accent); outline-offset: -4px; }
:global(.workorder-action-dialog) { display: flex; flex-direction: column; max-height: 90dvh; }
:global(.workorder-action-dialog .el-dialog__body) { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
:global(.workorder-action-dialog .el-dialog__footer) { flex-shrink: 0; }
.submission-history { display: grid; gap: 8px; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); overflow-wrap: anywhere; }
.submission-history article + article { padding-top: 8px; border-top: 1px solid var(--line); }
.acceptance-warning { margin-bottom: 16px; }
.segmented button { display: inline-flex; align-items: center; gap: 5px; }
.segmented button svg { width: 12px; }
@media (max-width: 600px) { .order-actions .btn { min-height: 40px; } }
</style>
