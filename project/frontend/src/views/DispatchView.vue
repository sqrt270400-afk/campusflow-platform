<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { AlertCircle, ArrowRight, Bot, Check, ClipboardList, FlaskConical, GitPullRequestArrow, ListChecks, Play, RefreshCw, Route, ShieldCheck } from 'lucide-vue-next'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { Site, Suggestion, WorkOrder } from '@/types'
import { shortReference, asRecord, asText, countWorkordersByStatus, displayLabel, errorText, firstValue, formatDate, identifier, siteId, siteLabelById, siteName, sourceOf, statusTone } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import WorkorderBoard from '@/components/WorkorderBoard.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'
import AutoDispatchPanel from '@/components/AutoDispatchPanel.vue'
import ManualWorkorderDialog from '@/components/ManualWorkorderDialog.vue'

const auth = useAuthStore()
const route = useRoute()
const activeTab = ref<'suggestions' | 'workorders' | 'auto'>(route.query.tab === 'workorders' ? 'workorders' : route.query.tab === 'auto' ? 'auto' : 'suggestions')
const suggestions = ref<Suggestion[]>([])
const orders = ref<WorkOrder[]>([])
const sites = ref<Site[]>([])
const preview = ref<Suggestion[] | null>(null)
const showPreview = ref(false)
const previewLoading = ref(false)
const visibleSuggestions = computed(() => showPreview.value ? preview.value || [] : suggestions.value)
const lastReceipt = ref<WorkOrder | null>(null)
const receiptId = ref('')
const pendingReceipt = ref<WorkOrder | null>(null)
const manualOpen = ref(false)
const selectedId = ref('')
const loading = ref(true)
const error = ref('')
const approving = ref(false)
const actionError = ref('')
const evaluateSite = ref('')
const evaluating = ref(false)
const evaluationResult = ref<unknown>(null)

const selected = computed(() => visibleSuggestions.value.find((item) => String(item.id) === selectedId.value) || visibleSuggestions.value[0] || null)
const pendingCount = computed(() => suggestions.value.filter((item) => ['PROPOSED', 'PENDING_REVIEW', 'PENDING'].includes(String(item.status || 'PROPOSED').toUpperCase())).length)
const orderStatusCounts = computed(() => countWorkordersByStatus(orders.value))
const waitingAssignments = computed(() => orderStatusCounts.value.get('PENDING_ASSIGNMENT') ?? 0)
const dispatchMetrics = computed(() => [
  { label: '待审核建议', value: pendingCount.value, unit: '条', icon: GitPullRequestArrow, tone: 'warn' },
  { label: '待派发工单', value: waitingAssignments.value, unit: '单', icon: ClipboardList },
  { label: '正在执行', value: orderStatusCounts.value.get('IN_PROGRESS') ?? 0, unit: '单', icon: Route },
  { label: '待验收', value: orderStatusCounts.value.get('PENDING_VERIFICATION') ?? 0, unit: '单', icon: ShieldCheck, tone: 'good' },
])
const constraintLabels: Record<string, string> = {
  DATA_VALIDITY: '数据有效性', QUALITY: '观测质量', THRESHOLD: '库存阈值',
  CONSECUTIVE: '连续触发次数', DURATION: '风险持续时长', MINIMUM_QUANTITY: '最小调拨量',
  DEDUPLICATION: '重复建议检查', COOLDOWN: '冷却时间', CANDIDATE: '候选路线',
  RESOURCE_CONSTRAINTS: '人员与车辆能力', MANUAL_REVIEW: '人工审核',
}
const constraintRows = computed(() => {
  if (!selected.value) return []
  const constraints = asRecord(selected.value.constraints)
  const raw = constraints.checks ?? firstValue(selected.value, ['constraint_checks', 'constraints', 'checks'])
  if (Array.isArray(raw)) return raw.map((item, index) => {
    const record = asRecord(item)
    const key = String(firstValue(record, ['check', 'code', 'key', 'name']) || index)
    return {
      key,
      label: asText(firstValue(record, ['label', 'name', 'title']), constraintLabels[key] || `约束 ${index + 1}`),
      status: asText(firstValue(record, ['status', 'result', 'state']), record.passed === true ? 'PASS' : record.passed === false ? 'BLOCKED' : 'NOT_MEASURED'),
      detail: asText(firstValue(record, ['message', 'reason', 'detail']), typeof item === 'string' ? item : ''),
      raw: item,
    }
  })
  return Object.entries(asRecord(raw)).map(([key, value], index) => {
    const record = asRecord(value)
    return {
      key,
      label: asText(firstValue(record, ['label', 'name', 'title']), constraintLabels[key] || `约束 ${index + 1}`),
      status: asText(firstValue(record, ['status', 'result', 'state']), typeof value === 'boolean' ? (value ? 'PASS' : 'BLOCKED') : typeof value === 'string' ? value : 'NOT_MEASURED'),
      detail: asText(firstValue(record, ['message', 'reason', 'detail'])),
      raw: value,
    }
  })
})
const canApprove = computed(() => !showPreview.value && auth.role === 'DISP' && selected.value?.status === 'PENDING_REVIEW')
const resources = computed(() => asRecord(asRecord(selected.value?.constraints).selected))

async function load() {
  if (loading.value && loadedOnce) return
  loadedOnce = true
  loading.value = true
  error.value = ''
  const results = await Promise.allSettled([api.workorders(receiptId.value || undefined), api.suggestions(typeof route.query.suggestion === 'string' ? route.query.suggestion : undefined), api.sites()] as const)
  const [orderResult, suggestionResult, siteResult] = results
  if (orderResult.status === 'fulfilled') orders.value = orderResult.value
  if (suggestionResult.status === 'fulfilled') suggestions.value = suggestionResult.value
  if (siteResult.status === 'fulfilled') sites.value = siteResult.value
  const errors = results.flatMap((item) => item.status === 'rejected' ? [errorText(item.reason)] : [])
  error.value = errors.join('；')
  if (!evaluateSite.value && sites.value.length) evaluateSite.value = String(siteId(sites.value[0]))
  loading.value = false
}
let loadedOnce = false

function manualSaved(order: WorkOrder) {
  activeTab.value = 'workorders'
  lastReceipt.value = order
  orders.value = [order, ...orders.value.filter((item) => item.id !== order.id)]
  void load()
}

async function openReceipt(order: WorkOrder) {
  activeTab.value = 'workorders'
  receiptId.value = ''
  await nextTick()
  receiptId.value = String(order.id)
}

function showAutoWorkorder(id: string) {
  activeTab.value = 'workorders'
  receiptId.value = id
  void load()
}

function manualClosed() {
  if (pendingReceipt.value) void openReceipt(pendingReceipt.value)
  pendingReceipt.value = null
}

async function togglePreview() {
  showPreview.value = !showPreview.value
  selectedId.value = ''
  actionError.value = ''
  if (!showPreview.value || preview.value) return
  previewLoading.value = true
  try { preview.value = (await api.demoSnapshot()).suggestions } catch (reason) { actionError.value = errorText(reason) }
  finally { previewLoading.value = false }
}

function choose(suggestion: Suggestion) {
  selectedId.value = String(suggestion.id)
  actionError.value = ''
}

function suggestionRoute(suggestion: Suggestion) {
  const source = identifier(firstValue(suggestion, ['source_site_id', 'from_site_id', 'origin_site_id']))
  const target = identifier(firstValue(suggestion, ['target_site_id', 'to_site_id', 'destination_site_id']))
  return { source, target }
}

async function approve() {
  if (!selected.value) return
  approving.value = true
  actionError.value = ''
  try {
    const { workorder } = await api.approveSuggestion(selected.value.id)
    ElMessage.success('建议已审核，工单待派发')
    manualSaved(workorder)
  } catch (reason) {
    actionError.value = errorText(reason)
  } finally {
    approving.value = false
  }
}

async function reject() {
  if (!selected.value) return
  try {
    const result = await ElMessageBox.prompt('请填写驳回原因；驳回不会创建工单或改变库存。', '驳回调度建议', { confirmButtonText: '确认驳回', cancelButtonText: '返回', inputPlaceholder: '记录质量、约束或业务依据', inputValidator: (value: string) => Boolean(value.trim()) || '驳回原因不能为空' })
    approving.value = true
    actionError.value = ''
    await api.rejectSuggestion(selected.value.id, result.value.trim())
    ElMessage.success('建议已驳回，未创建工单')
    await load()
  } catch (reason) {
    if (reason !== 'cancel' && reason !== 'close') actionError.value = errorText(reason)
  } finally {
    approving.value = false
  }
}

async function evaluate() {
  if (!evaluateSite.value) return
  evaluating.value = true
  actionError.value = ''
  evaluationResult.value = null
  try {
    evaluationResult.value = await api.evaluateDispatch(evaluateSite.value)
    ElMessage.success('评估请求已由后端处理')
    await load()
  } catch (reason) {
    actionError.value = errorText(reason)
  } finally {
    evaluating.value = false
  }
}

watch(() => route.query.tab, (tab) => { if (tab === 'workorders') activeTab.value = 'workorders' })
watch(() => route.query.order, (id) => { if (typeof id === 'string') receiptId.value = id }, { immediate: true })
watch(() => route.query.suggestion, (id) => {
  if (typeof id !== 'string') return
  activeTab.value = 'suggestions'
  showPreview.value = false
  selectedId.value = id
}, { immediate: true })
watch(() => [route.query.order, route.query.suggestion], () => { void load() })
onMounted(load)
</script>

<template>
  <div class="page dispatch-page">
    <PageHeader eyebrow="调度工作台" title="调度建议与工单" description="审查站点风险、派发内部工单，并跟踪执行进度。">
      <template #actions><button v-if="auth.role === 'DISP'" class="btn" @click="activeTab = 'auto'"><Bot />调度自动化</button><button v-if="auth.role === 'DISP'" class="btn btn-primary" @click="manualOpen = true"><ClipboardList />手动创建工单</button><button class="btn" :disabled="loading" @click="load"><RefreshCw />同步业务数据</button></template>
    </PageHeader>
    <PageMetrics v-if="!loading && !error" label="运行库调度进度" :items="dispatchMetrics" />
    <div class="dispatch-tabs segmented" role="group" aria-label="调度页面"><button :aria-pressed="activeTab === 'suggestions'" :class="{ active: activeTab === 'suggestions' }" @click="activeTab = 'suggestions'"><GitPullRequestArrow />调度建议 <span>{{ pendingCount }} 待审</span></button><button :aria-pressed="activeTab === 'auto'" :class="{ active: activeTab === 'auto' }" @click="activeTab = 'auto'"><Bot />AI 自动调度</button><button :aria-pressed="activeTab === 'workorders'" :class="{ active: activeTab === 'workorders' }" @click="activeTab = 'workorders'"><ClipboardList />工单 <span>{{ waitingAssignments }} 待派</span></button></div>
    <div v-if="error" class="error-banner load-error"><AlertCircle /><span>部分数据加载失败：{{ error }}</span><button class="btn btn-sm" @click="load">重试</button></div>

    <Transition name="quick-panel" mode="out-in">
    <section v-if="activeTab === 'suggestions'" key="suggestions" aria-label="调度建议">
      <section v-if="auth.role === 'DISP' && !showPreview" class="evaluation-bar panel">
        <div><Play /><span><strong>触发站点风险评估</strong><small>按固定约束顺序由后端评估，前端不预判结果</small></span></div>
        <el-select v-model="evaluateSite" filterable aria-label="风险评估站点" placeholder="选择站点"><el-option v-for="site in sites" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select>
        <button class="btn btn-primary" :disabled="evaluating || !evaluateSite" @click="evaluate"><FlaskConical />{{ evaluating ? '评估中…' : '开始评估' }}</button>
      </section>
      <div v-if="actionError" class="error-banner action-error"><AlertCircle /><span>{{ actionError }}</span></div>
      <JsonBlock v-if="evaluationResult !== null && !showPreview" class="evaluation-result" title="最近评估响应" :value="evaluationResult" />
      <div class="preview-toolbar"><span>{{ showPreview ? '演示样例 · 只读' : `${displayLabel(auth.environment)}运行库` }}</span><button class="btn btn-sm" :aria-pressed="showPreview" @click="togglePreview">{{ showPreview ? '返回运行库' : '查看只读样例' }}</button></div>
      <DataState :loading="showPreview ? previewLoading : loading && !suggestions.length" :empty="!visibleSuggestions.length" empty-title="暂无调度建议" empty-text="可选择一个站点开始风险评估。">
        <div class="suggestion-layout">
          <section class="suggestion-list panel">
            <div class="panel-header"><div class="panel-title"><GitPullRequestArrow />建议队列</div><span class="panel-subtitle">{{ visibleSuggestions.length }} 条</span></div>
            <button v-for="suggestion in visibleSuggestions" :key="String(suggestion.id)" :data-suggestion-id="suggestion.id" :aria-pressed="selected?.id === suggestion.id" :class="{ active: selected?.id === suggestion.id }" @click="choose(suggestion)">
              <div class="suggestion-card-top"><span class="suggestion-id">任务编号 {{ shortReference(suggestion.id) }}</span><StatusBadge :label="asText(suggestion.status_label, String(suggestion.status || 'PROPOSED'))" :tone="statusTone(suggestion.status || 'PROPOSED')" /></div>
              <div class="suggestion-route"><span>{{ siteLabelById(sites, suggestionRoute(suggestion).source) }}</span><ArrowRight /><span>{{ siteLabelById(sites, suggestionRoute(suggestion).target) }}</span></div>
              <div class="suggestion-card-bottom"><span><strong>{{ firstValue(suggestion, ['quantity', 'planned_quantity']) ?? '—' }}</strong> 辆</span><SourceTag :source="sourceOf(suggestion)" compact /></div>
            </button>
          </section>

          <section v-if="selected" class="suggestion-detail panel">
            <div class="panel-header"><div class="panel-title"><ListChecks />建议详情 <span class="panel-subtitle">任务编号 {{ shortReference(selected.id) }}</span></div><div class="detail-tags"><SourceTag :source="sourceOf(selected)" /></div></div>
            <div class="suggestion-detail-body">
              <div class="detail-hero"><div><span class="section-label">调出站 → 调入站</span><h2>{{ siteLabelById(sites, suggestionRoute(selected).source) }} <ArrowRight /> {{ siteLabelById(sites, suggestionRoute(selected).target) }}</h2><div class="timeline-return-links"><RouterLink v-for="endpoint in [...new Set(Object.values(suggestionRoute(selected)).filter(Boolean))]" :key="endpoint" :to="{ path: '/dashboard', query: { site: String(endpoint) } }">{{ siteLabelById(sites, endpoint) }}时间线</RouterLink></div><p>{{ asText(firstValue(selected, ['reason', 'explanation', 'rationale']), '后端未提供文字解释，请查看输入快照。') }}</p></div><div class="transfer-quantity"><span>计划调拨</span><strong>{{ firstValue(selected, ['quantity', 'planned_quantity']) ?? '—' }} <small>辆</small></strong></div></div>
              <div class="data-grid suggestion-facts">
                <div class="data-cell"><div class="data-label">参数版本</div><div class="data-value">{{ asText(firstValue(selected, ['parameter_version', 'config_version', 'rule_version'])) }}</div></div>
                <div class="data-cell"><div class="data-label">有效期</div><div class="data-value">{{ formatDate(firstValue(selected, ['expires_at', 'valid_until'])) }}</div></div>
                <div class="data-cell"><div class="data-label">评估路线</div><div class="data-value">{{ asText(firstValue(selected, ['route_id', 'route_summary', 'distance']), '未测量') }}</div></div>
                <div class="data-cell"><div class="data-label">资源约束</div><div class="data-value">人员 {{ asText(resources.personnel_capacity) }} 辆 · 车辆 {{ asText(resources.vehicle_capacity) }} 辆</div></div>
              </div>
              <div class="constraint-section"><div class="subsection-title"><ShieldCheck />约束检查 <span>{{ constraintRows.length }} 项</span></div><div v-if="constraintRows.length" class="constraint-list"><div v-for="row in constraintRows" :key="row.key"><StatusBadge :label="row.status" :tone="statusTone(row.status)" /><span><strong>{{ row.label }}</strong><small v-if="row.detail">{{ row.detail }}</small></span></div></div><div v-else class="small-empty">暂无逐项约束结果。</div></div>
              <div class="snapshot-grid"><JsonBlock title="输入快照" :value="firstValue(selected, ['input_snapshot', 'snapshot', 'inputs']) || {}" /><JsonBlock title="资源与审核记录" :value="{ resources: selected.constraints, status: selected.status, correlation_id: selected.correlation_id }" /></div>
              <AiAdvicePanel v-if="!showPreview" scope="dispatch" :item-id="String(selected.id)" title="AI 调度复核" />
              <div class="manual-review-note"><Route /><span><strong>默认人工审核</strong><small>建议审核与派单不会直接改变库存；验收通过是单车调拨入账依据。</small></span></div>
              <div class="suggestion-actions"><span>通过审核后创建工单。审核结果和原因将保留。</span><button v-if="canApprove" class="btn" :disabled="approving" @click="reject">驳回建议</button><button v-if="canApprove" class="btn btn-primary" :disabled="approving" @click="approve"><Check />{{ approving ? '正在审核…' : '通过审核并生成工单' }}</button></div>
            </div>
          </section>
        </div>
      </DataState>
    </section>

    <section v-else-if="activeTab === 'workorders'" key="workorders" aria-label="工单处理">
      <div v-if="lastReceipt" class="oa-intro"><span><ShieldCheck />最近工单回执</span><p>工单编号 {{ shortReference(lastReceipt.id) }}</p><button class="btn btn-sm" @click="openReceipt(lastReceipt)">查看工单</button></div>
      <WorkorderBoard :orders="orders" :sites="sites" :loading="loading" :receipt-id="receiptId" @refresh="load" />
    </section>
    <section v-else key="auto" aria-label="AI 自动调度">
      <AutoDispatchPanel :sites="sites" @refresh="load" @show-workorder="showAutoWorkorder" />
    </section>
    </Transition>
    <ManualWorkorderDialog v-model="manualOpen" @saved="manualSaved" @open-order="pendingReceipt = $event" @closed="manualClosed" />
  </div>
</template>

<style scoped>
.dispatch-tabs { margin-bottom: 16px; }
.dispatch-tabs button { display: flex; align-items: center; gap: 7px; min-height: 36px; font-size: 13px; }
.dispatch-tabs svg { width: 13px; }
.dispatch-tabs button span { padding: 2px 6px; color: var(--accent); font-family: var(--mono); font-size: 10px; background: var(--accent-dim); border-radius: var(--radius-xs); white-space: nowrap; }
.preview-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; color: var(--muted); font-size: 12px; }
.quick-panel-enter-active { transition: opacity var(--motion-base) var(--ease-out), transform var(--motion-base) var(--ease-out); }
.quick-panel-leave-active { transition: opacity 90ms ease-in; }
.quick-panel-enter-from { opacity: 0; transform: translateY(5px); }
.quick-panel-leave-to { opacity: 0; }
.load-error, .action-error { margin-bottom: 14px; }
.load-error .btn { margin-left: auto; }
.evaluation-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; padding: 12px 14px; }
.evaluation-bar > div:first-child { display: flex; flex: 1; align-items: center; gap: 10px; }
.evaluation-bar > div:first-child > svg { width: 16px; color: var(--accent); }
.evaluation-bar strong, .evaluation-bar small { display: block; }
.evaluation-bar strong { font-size: 14px; font-weight: 560; }
.evaluation-bar small { margin-top: 4px; color: var(--muted); font-size: 12px; }
.evaluation-bar .el-select { width: 190px; }
.evaluation-result { margin-bottom: 14px; }
.suggestion-layout { display: grid; grid-template-columns: 310px minmax(0, 1fr); gap: 16px; align-items: start; }
.suggestion-list { max-height: 820px; overflow-y: auto; }
.suggestion-list > button { position: relative; display: block; width: 100%; padding: 15px 16px; color: var(--text); text-align: left; cursor: pointer; background: transparent; border: 0; border-bottom: 1px solid var(--line); }
.suggestion-list > button:hover, .suggestion-list > button.active { background: var(--surface-raised); }
.suggestion-list > button::before { position: absolute; inset: 14px auto 14px 0; width: 3px; border-radius: var(--radius-pill); background: var(--accent); content: ''; opacity: 0; transform: scaleY(.4); transition: opacity var(--motion-base) var(--ease-out), transform var(--motion-base) var(--ease-out); }
.suggestion-list > button.active::before { opacity: 1; transform: scaleY(1); }
.suggestion-card-top, .suggestion-card-bottom, .suggestion-route { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.suggestion-id { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-family: var(--mono); font-size: 10px; }
.suggestion-route { justify-content: flex-start; margin: 10px 0; font-size: 13px; }
.suggestion-route span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.suggestion-route svg { flex-shrink: 0; width: 13px; color: var(--accent); }
.suggestion-card-bottom { color: var(--muted); font-size: 9px; }
.suggestion-card-bottom strong { color: var(--text); font-family: var(--mono); font-size: 19px; font-weight: 500; }
.suggestion-detail .panel-header { flex-wrap: wrap; }
.suggestion-detail .panel-title { min-width: 0; flex-wrap: wrap; }
.suggestion-detail .panel-subtitle { overflow-wrap: anywhere; }
.detail-tags { display: flex; flex-wrap: wrap; gap: 7px; }
.proposed-tag { display: inline-flex; align-items: center; padding: 3px 6px; color: var(--amber); font-family: var(--mono); font-size: 8px; border: 1px solid rgba(238,183,93,.2); border-radius: 3px; }
.suggestion-detail-body { padding: 20px; }
.detail-hero { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 20px; }
.detail-hero h2 { display: flex; align-items: center; gap: 10px; margin-top: 8px; font-size: 21px; font-weight: 540; }
.detail-hero h2 svg { width: 18px; color: var(--accent); }
.timeline-return-links { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; font-size: 12px; }
.timeline-return-links a { color: var(--accent); text-decoration: underline; }
.detail-hero p { max-width: 600px; margin-top: 10px; color: var(--text-soft); font-size: 13px; line-height: 1.7; text-wrap: pretty; }
.transfer-quantity { flex-shrink: 0; min-width: 112px; padding: 10px 14px; text-align: right; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.transfer-quantity strong { display: block; margin-top: 5px; color: var(--accent); font-family: var(--mono); font-size: 34px; font-weight: 550; line-height: 1.1; }
.transfer-quantity span, .transfer-quantity small { color: var(--muted); font-family: var(--font-ui); font-size: 12px; }
.suggestion-facts { margin-bottom: 22px; }
.subsection-title { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; font-size: 12px; }
.subsection-title svg { width: 14px; color: var(--accent); }
.subsection-title span { color: var(--muted); font-family: var(--mono); font-size: 9px; }
.constraint-list { border: 1px solid var(--line); border-radius: 6px; }
.constraint-list > div { display: flex; align-items: center; gap: 11px; min-height: 47px; padding: 8px 11px; border-bottom: 1px solid var(--line); }
.constraint-list > div:last-child { border-bottom: 0; }
.constraint-list > div > span:not(.status-badge) { flex: 1; }
.constraint-list strong, .constraint-list small { display: block; }
.constraint-list strong { font-size: 10px; font-weight: 500; }
.constraint-list small { margin-top: 3px; color: var(--muted); font-size: 9px; }
.snapshot-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 16px; align-items: start; }
.manual-review-note { display: flex; align-items: center; gap: 10px; margin-top: 18px; padding: 12px; background: rgba(98,189,230,.04); border-left: 2px solid var(--cyan); }
.manual-review-note > svg { width: 16px; color: var(--cyan); }
.manual-review-note strong, .manual-review-note small { display: block; }
.manual-review-note strong { font-size: 10px; font-weight: 500; }
.manual-review-note small { margin-top: 4px; color: var(--muted); font-size: 9px; }
.suggestion-actions { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-top: 18px; }
.suggestion-actions > span { max-width: 400px; color: var(--muted); font-size: 9px; line-height: 1.6; }
.small-empty { padding: 18px; color: var(--muted); font-size: 10px; text-align: center; }
.oa-intro { display: flex; align-items: center; gap: 14px; margin-bottom: 14px; padding: 10px 13px; background: rgba(13,19,27,.6); border: 1px solid var(--line); border-radius: 6px; }
.oa-intro > span:first-child { display: flex; align-items: center; gap: 7px; color: var(--accent); font-size: 10px; white-space: nowrap; }
.oa-intro svg { width: 13px; }
.oa-intro p { flex: 1; color: var(--muted); font-size: 9px; line-height: 1.5; }
@media (max-width: 1000px) { .suggestion-layout { grid-template-columns: 260px minmax(0, 1fr); } .snapshot-grid { grid-template-columns: 1fr; } .detail-hero h2 { flex-wrap: wrap; font-size: 18px; } }
@media (max-width: 760px) { .suggestion-layout { grid-template-columns: 1fr; } .suggestion-list { display: flex; max-height: none; overflow-x: auto; } .suggestion-list .panel-header { display: none; } .suggestion-list > button { flex: 0 0 250px; border-right: 1px solid var(--line); border-bottom: 0; } .evaluation-bar { flex-wrap: wrap; } .evaluation-bar > div:first-child { flex-basis: 100%; } .evaluation-bar .el-select { flex: 1; } }
@media (max-width: 600px) { .suggestion-detail-body { padding: 14px; } .detail-hero { flex-direction: column; gap: 12px; } .transfer-quantity { display: flex; justify-content: space-between; align-items: center; width: 100%; text-align: left; } .transfer-quantity strong { margin-top: 0; font-size: 28px; } .suggestion-actions { align-items: stretch; flex-direction: column; } .oa-intro { align-items: flex-start; flex-wrap: wrap; } .oa-intro p { flex-basis: 100%; order: 3; } }
</style>
