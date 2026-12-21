<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, BarChart3, Bot, BrainCircuit, FlaskConical, ScanLine, Send, ShieldCheck, Sparkles, UserRound } from 'lucide-vue-next'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import DataState from '@/components/DataState.vue'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { useDemoStore } from '@/stores/demo'
import type { Role } from '@/types'
import { aiCountOf, capacityOf, displayLabel, errorText, firstValue, formatDate, formatQuantity, inventoryOf, optionalNumber, riskOf, siteId, siteName, sourceOf } from '@/utils/domain'
import { forecastInventory } from '@/utils/forecast'

interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  text: string
  createdAt: string
  model?: string
}

interface Capability {
  title: string
  caption: string
  description: string
  icon: typeof BrainCircuit
  path?: string
  roles: Role[]
  action?: 'ask'
}

const auth = useAuthStore()
const demo = useDemoStore()
const router = useRouter()
const scope = ref<'dashboard' | 'site'>('dashboard')
const selectedSiteId = ref('')
const question = ref('')
const messages = ref<ChatMessage[]>([])
const busy = ref(false)
const error = ref('')
const configured = ref(true)
const model = ref('campusflow-decision-v1.0')
const modelMessage = ref('')
const chatStream = ref<HTMLElement>()
const questionInput = ref<HTMLTextAreaElement>()
let request: AbortController | undefined
let statusRequest: AbortController | undefined
let messageId = 0

const sites = computed(() => demo.dashboard?.sites || [])
const selectedSite = computed(() => sites.value.find((site) => String(siteId(site)) === selectedSiteId.value) || null)
const activeSiteName = computed(() => selectedSite.value ? siteName(selectedSite.value) : '当前站点')
const totalInventory = computed(() => sites.value.reduce((total, site) => total + (inventoryOf(site) ?? 0), 0))
const totalCapacity = computed(() => sites.value.reduce((total, site) => total + (capacityOf(site) ?? 0), 0))
const riskCount = computed(() => sites.value.filter((site) => !['NORMAL', 'LOW', 'OK', 'HEALTHY', 'NOT_MEASURED'].includes(riskOf(site))).length)
const analysisMetrics = computed(() => [
  { label: '可分析站点', value: demo.dashboard ? sites.value.length : null, unit: '站', icon: BrainCircuit },
  { label: '已有模型计数的站点', value: demo.dashboard ? sites.value.filter((site) => aiCountOf(site) !== null).length : null, unit: '站', icon: ScanLine },
  { label: '有可用预测的站点', value: demo.dashboard ? sites.value.filter((site) => site.forecasts?.some((point) => forecastInventory(point) !== null)).length : null, unit: '站', icon: BarChart3 },
  { label: '本次会话已完成分析', value: messages.value.filter(({ role }) => role === 'assistant').length, unit: '次', icon: Sparkles, tone: 'good' },
])
const canSubmit = computed(() => configured.value && !busy.value && Boolean(question.value.trim()) && (scope.value === 'dashboard' || Boolean(selectedSiteId.value)))
const quickPrompts = computed(() => scope.value === 'dashboard'
  ? ['全校哪些站点应该优先调拨？', '分析当前库存风险并给出调度顺序', '上课前应该如何准备车辆？']
  : [`${activeSiteName.value}需要补车还是调出？`, `结合邻近站点分析${activeSiteName.value}的调度空间`, `当前库存是否处于合理区间？`])
const capabilities: Capability[] = [
  { title: '智能调度研判', caption: 'DECISION ENGINE', description: '基于实时运营台账与开放路线，生成可复核的多约束调度建议。', icon: BrainCircuit, roles: ['ADM', 'DISP', 'AI', 'ACC', 'OPS'], action: 'ask' },
  { title: '视觉识别复核', caption: 'VISION REVIEW', description: '从监控画面截帧识别，对比图片观测与运营库存。', icon: ScanLine, path: '/vision', roles: ['AI', 'DISP', 'ACC'] },
  { title: '潮汐预测分析', caption: 'TIDAL FORECAST', description: '查看 5、15、30 分钟推算，提前准备调度预案。', icon: BarChart3, path: '/forecasts', roles: ['AI', 'DISP'] },
  { title: '仿真回放验证', caption: 'SIMULATION LAB', description: '用隔离情景验证规则，不把仿真结果当成真实成效。', icon: FlaskConical, path: '/simulation', roles: ['AI', 'DISP', 'ADM'] },
]

watch(sites, (items) => {
  if (!items.length) selectedSiteId.value = ''
  else if (!selectedSite.value) selectedSiteId.value = String(siteId(items[0]!))
}, { immediate: true })

watch([scope, selectedSiteId], () => {
  request?.abort()
  request = undefined
  busy.value = false
  error.value = ''
})

async function loadStatus() {
  statusRequest?.abort()
  statusRequest = new AbortController()
  try {
    const status = await api.aiStatus(statusRequest.signal)
    configured.value = status.configured
    model.value = status.model || 'campusflow-decision-v1.0'
    modelMessage.value = status.message || ''
  } catch (reason) {
    configured.value = false
    modelMessage.value = errorText(reason)
  }
}

async function scrollToLatest() {
  await nextTick()
  chatStream.value?.scrollTo({ top: chatStream.value.scrollHeight, behavior: 'smooth' })
}

async function ask(preset?: string) {
  const text = (preset ?? question.value).trim()
  if (!text || busy.value || !configured.value) return
  if (scope.value === 'site' && !selectedSiteId.value) {
    error.value = '请先选择一个站点'
    return
  }
  error.value = ''
  messages.value.push({ id: ++messageId, role: 'user', text, createdAt: new Date().toISOString() })
  question.value = ''
  busy.value = true
  const controller = new AbortController()
  request = controller
  await scrollToLatest()
  try {
    const result = await api.aiAdvice({ scope: scope.value, item_id: scope.value === 'site' ? selectedSiteId.value : undefined, question: text }, controller.signal)
    messages.value.push({ id: ++messageId, role: 'assistant', text: result.text, createdAt: result.snapshot_at, model: result.model })
  } catch (reason) {
    if (!controller.signal.aborted) error.value = errorText(reason)
  } finally {
    if (request === controller) {
      request = undefined
      busy.value = false
    }
    await scrollToLatest()
  }
}

function askPreset(text: string) {
  if (!busy.value) void ask(text)
}

function handleEnter(event: KeyboardEvent) {
  if (event.shiftKey) return
  event.preventDefault()
  void ask()
}

function clearMessages() {
  if (!busy.value) messages.value = []
}

function openCapability(capability: Capability) {
  if (capability.action === 'ask') {
    questionInput.value?.focus()
    return
  }
  if (capability.path && auth.hasRole(capability.roles)) void router.push(capability.path)
}

onMounted(() => {
  demo.start(true)
  void loadStatus()
})

onBeforeUnmount(() => {
  request?.abort()
  statusRequest?.abort()
  demo.stop()
})
</script>

<template>
  <div class="page ai-hub-page">
    <PageHeader eyebrow="多约束规则推理" title="智能决策中枢" description="融合站点实时运营台账、安全库存阈值、开放调拨路线与潮汐预测窗口，生成可追溯的人工决策参考。">
      <template #actions>
        <div class="model-status" :class="{ offline: !configured }"><i></i><div><strong>{{ configured ? '本地决策引擎已就绪' : '决策引擎未就绪' }}</strong><span>{{ model }}</span></div></div>
      </template>
    </PageHeader>
    <PageMetrics label="决策引擎概况" :items="analysisMetrics" />

    <section class="ai-capabilities" aria-label="AI 能力入口">
      <button v-for="capability in capabilities" :key="capability.title" type="button" class="capability-card" :disabled="Boolean(capability.path && !auth.hasRole(capability.roles))" @click="openCapability(capability)">
        <span class="capability-icon"><component :is="capability.icon" aria-hidden="true" /></span>
        <span class="capability-copy"><small>{{ capability.caption }}</small><strong>{{ capability.title }}</strong><span>{{ capability.description }}</span></span>
        <ArrowRight v-if="!capability.path || auth.hasRole(capability.roles)" class="capability-arrow" aria-hidden="true" />
      </button>
    </section>


    <div class="ai-workspace">
      <section class="panel ai-chat-panel">
        <header class="panel-header chat-header">
          <div class="panel-title"><Bot aria-hidden="true" /><div><h2>智能调度研判问答</h2><span class="panel-subtitle">基于实时台账与路网约束的本地规则分析</span></div></div>
          <button type="button" class="clear-chat" :disabled="!messages.length || busy" @click="clearMessages">清空记录</button>
        </header>
        <div class="analysis-context">
          <div class="segmented" aria-label="分析范围">
            <button type="button" :class="{ active: scope === 'dashboard' }" @click="scope = 'dashboard'">全校态势</button>
            <button type="button" :class="{ active: scope === 'site' }" @click="scope = 'site'">单站分析</button>
          </div>
          <select v-if="scope === 'site'" v-model="selectedSiteId" aria-label="选择分析站点" :disabled="!sites.length || busy">
            <option v-for="site in sites" :key="siteId(site)" :value="String(siteId(site))">{{ siteName(site) }}</option>
          </select>
          <span class="context-secure"><ShieldCheck aria-hidden="true" />本地实时台账 · 离线规则推理</span>
        </div>

        <div ref="chatStream" class="chat-stream" aria-live="polite">
          <div v-if="!messages.length && !busy" class="ai-empty">
            <div class="ai-orb"><span></span><i></i><BrainCircuit aria-hidden="true" /></div>
            <h3>从一个调度问题开始</h3>
            <p>决策引擎结合实时运营台账、开放路线与你的问题生成三段式人工建议。</p>
          </div>
          <article v-for="message in messages" :key="message.id" class="chat-message" :class="message.role">
            <span class="message-avatar"><UserRound v-if="message.role === 'user'" aria-hidden="true" /><Sparkles v-else aria-hidden="true" /></span>
            <div class="message-body">
              <div class="message-meta"><strong>{{ message.role === 'user' ? '调度员提问' : '智能决策引擎' }}</strong><span>{{ formatDate(message.createdAt) }}</span></div>
              <p>{{ message.text }}</p>
              <small v-if="message.model">{{ message.model }} · 本地规则推理 · 供人工确认</small>
            </div>
          </article>
          <div v-if="busy" class="chat-message assistant pending">
            <span class="message-avatar"><Sparkles aria-hidden="true" /></span>
            <div class="message-body"><div class="message-meta"><strong>智能决策引擎</strong><span>正在执行多约束规则评估</span></div><div class="thinking"><i></i><i></i><i></i><span>正在形成调度建议</span></div></div>
          </div>
        </div>

        <div class="prompt-area">
          <div class="prompt-chips"><button v-for="prompt in quickPrompts" :key="prompt" type="button" :disabled="busy || !configured" @click="askPreset(prompt)">{{ prompt }}</button></div>
          <div v-if="error || modelMessage" class="chat-error" role="alert">{{ error || modelMessage }}</div>
          <form class="question-box" @submit.prevent="ask()">
            <textarea ref="questionInput" v-model="question" rows="3" maxlength="300" :disabled="busy || !configured" placeholder="输入调度问题，例如：哪些站点需要在上课前补车？" aria-label="输入 AI 调度问题" @keydown.enter="handleEnter"></textarea>
            <div class="question-footer"><span>{{ question.length }}/300 · Enter 发送 · Shift+Enter 换行</span><button type="submit" class="btn btn-primary" :disabled="!canSubmit"><Send aria-hidden="true" />{{ busy ? '分析中' : '发送分析' }}</button></div>
          </form>
          <p class="chat-boundary">每次提问都是独立分析，不保存对话，不自动派发工单或修改库存。</p>
        </div>
      </section>

      <aside class="ai-side">
        <section class="panel data-basis-panel">
          <header class="panel-header"><div class="panel-title"><BrainCircuit aria-hidden="true" /><h2>页面数据快照</h2></div><span class="basis-tag">{{ scope === 'dashboard' ? '全校' : '单站' }}</span></header>
          <DataState :loading="demo.loading && !demo.dashboard" :error="demo.error" :empty="!sites.length" empty-title="暂无站点数据" empty-text="页面快照仅用于展示，不会发送给模型。" @retry="demo.refresh">
            <div class="basis-content">
              <template v-if="scope === 'site' && selectedSite">
                <div class="basis-site"><span>分析站点</span><strong>{{ siteName(selectedSite) }}</strong><small>{{ siteId(selectedSite) }} · {{ displayLabel(sourceOf(selectedSite)) }}</small></div>
                <div class="basis-metrics"><div><span>运营库存</span><strong>{{ formatQuantity(inventoryOf(selectedSite)) }}</strong></div><div><span>站点容量</span><strong>{{ formatQuantity(capacityOf(selectedSite)) }}</strong></div><div><span>目标库存</span><strong>{{ formatQuantity(optionalNumber(firstValue(selectedSite, ['target_quantity']))) }}</strong></div><div><span>风险状态</span><strong>{{ displayLabel(riskOf(selectedSite)) }}</strong></div></div>
                <p class="basis-time">台账时间 {{ formatDate(firstValue(selectedSite, ['last_valid_at', 'updated_at'])) }}</p>
              </template>
              <template v-else>
                <div class="basis-metrics global"><div><span>运营库存</span><strong>{{ formatQuantity(totalInventory) }}</strong></div><div><span>总容量</span><strong>{{ formatQuantity(totalCapacity) }}</strong></div><div><span>风险站点</span><strong>{{ riskCount }} 站</strong></div><div><span>接入站点</span><strong>{{ sites.length }} 站</strong></div></div>
                <p class="basis-time">快照时间 {{ formatDate(demo.dashboard?.generated_at) }}</p>
              </template>
              <p class="basis-note">这是当前实时运营快照，决策引擎结合安全阈值、邻站余量与开放路线进行本地规则评估。</p>
            </div>
          </DataState>
        </section>

        <section class="panel workflow-panel">
          <header class="panel-header"><div class="panel-title"><Sparkles aria-hidden="true" /><h2>智能调度工作流</h2></div></header>
          <ol class="ai-workflow">
            <li><span>01</span><div><strong>感知</strong><p>监控截帧识别，图片观测与台账分开表述。</p></div></li>
            <li><span>02</span><div><strong>分析</strong><p>比较库存阈值、邻站余量和开放路线。</p></div></li>
            <li><span>03</span><div><strong>推演</strong><p>通过预测与隔离仿真评估后续调度场景。</p></div></li>
            <li><span>04</span><div><strong>人工确认</strong><p>调度员复核后创建工单，执行人与验收人独立。</p></div></li>
          </ol>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.ai-hub-page { --ai-cyan: #67e8f9; --ai-violet: #a99bff; position: relative; max-width: 1680px; }
.ai-hub-page::before { position: fixed; z-index: -1; inset: 0; pointer-events: none; content: ''; background: radial-gradient(circle at 38% 0%, rgba(103,232,249,.055), transparent 33%), radial-gradient(circle at 90% 38%, rgba(169,155,255,.045), transparent 28%); }
.model-status { display: flex; align-items: center; gap: 10px; min-width: 168px; padding: 9px 12px; background: rgba(71,221,176,.06); border: 1px solid rgba(71,221,176,.2); border-radius: var(--radius-md); }
.model-status > i { width: 8px; height: 8px; background: var(--accent); border-radius: 50%; box-shadow: 0 0 12px rgba(71,221,176,.65); }
.model-status strong, .model-status span { display: block; }
.model-status strong { font-size: 12px; font-weight: 550; }
.model-status span { margin-top: 2px; color: var(--text-soft); font-family: var(--mono); font-size: 9px; }
.model-status.offline { background: rgba(238,183,93,.06); border-color: rgba(238,183,93,.22); }
.model-status.offline > i { background: var(--amber); box-shadow: none; }
.ai-capabilities { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.capability-card { position: relative; display: grid; grid-template-columns: 38px minmax(0, 1fr) 16px; align-items: start; gap: 11px; min-width: 0; padding: 15px; text-align: left; cursor: pointer; background: linear-gradient(135deg, rgba(103,232,249,.035), var(--surface) 48%); border: 1px solid var(--line); border-radius: var(--radius-lg); transition: transform var(--motion-base) var(--ease-out), border-color var(--motion-base) var(--ease-out), background var(--motion-base) var(--ease-out); }
.capability-card:hover:not(:disabled) { background: linear-gradient(135deg, rgba(103,232,249,.075), var(--surface-raised) 55%); border-color: rgba(103,232,249,.32); transform: translateY(-3px); }
.capability-card:disabled { cursor: not-allowed; opacity: .45; }
.capability-icon { display: grid; width: 38px; height: 38px; place-items: center; color: var(--ai-cyan); background: rgba(103,232,249,.075); border: 1px solid rgba(103,232,249,.18); border-radius: 11px; }
.capability-icon svg { width: 19px; height: 19px; }
.capability-copy { display: flex; min-width: 0; flex-direction: column; }
.capability-copy small { color: var(--ai-cyan); font-family: var(--mono); font-size: 8px; letter-spacing: .12em; }
.capability-copy strong { margin-top: 4px; font-size: 14px; font-weight: 580; }
.capability-copy > span { margin-top: 6px; color: var(--text-soft); font-size: 11px; line-height: 1.55; }
.capability-arrow { width: 14px; margin-top: 3px; color: var(--muted); }
.ai-workspace { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 14px; min-height: 650px; height: calc(100dvh - 300px); }
.ai-chat-panel { display: grid; grid-template-rows: auto auto minmax(220px, 1fr) auto; min-width: 0; min-height: 0; overflow: hidden; }
.chat-header { min-height: 62px; }
.chat-header .panel-title > svg, .data-basis-panel .panel-title > svg { color: var(--ai-cyan); }
.clear-chat { padding: 5px 8px; color: var(--muted); font-size: 11px; cursor: pointer; background: transparent; border: 0; }
.clear-chat:hover:not(:disabled) { color: var(--text); }
.clear-chat:disabled { opacity: .4; }
.analysis-context { display: flex; align-items: center; gap: 10px; padding: 10px 14px; background: rgba(103,232,249,.018); border-bottom: 1px solid var(--line); }
.analysis-context .segmented { display: flex; flex: none; }
.analysis-context select { min-width: 190px; min-height: 36px; }
.context-secure { display: inline-flex; align-items: center; gap: 5px; margin-left: auto; color: var(--text-soft); font-size: 10px; white-space: nowrap; }
.context-secure svg { width: 13px; color: var(--accent); }
.chat-stream { min-height: 0; padding: 20px; overflow-y: auto; scroll-behavior: smooth; }
.ai-empty { display: flex; max-width: 480px; min-height: 100%; margin: auto; flex-direction: column; align-items: center; justify-content: center; text-align: center; }
.ai-empty h3 { margin-top: 20px; font-size: 19px; font-weight: 560; letter-spacing: .02em; }
.ai-empty p { max-width: 420px; margin-top: 9px; color: var(--text-soft); font-size: 12px; line-height: 1.75; }
.ai-orb { position: relative; display: grid; width: 82px; height: 82px; place-items: center; color: var(--ai-cyan); background: radial-gradient(circle, rgba(103,232,249,.13), rgba(169,155,255,.035) 55%, transparent 70%); border: 1px solid rgba(103,232,249,.22); border-radius: 50%; box-shadow: 0 0 44px rgba(103,232,249,.08); }
.ai-orb::before, .ai-orb::after, .ai-orb > span { position: absolute; content: ''; border: 1px solid rgba(103,232,249,.14); border-radius: 50%; animation: ai-pulse 3s ease-out infinite; }
.ai-orb::before { inset: -12px; }
.ai-orb::after { inset: -24px; animation-delay: 1s; }
.ai-orb > span { inset: -36px; animation-delay: 2s; }
.ai-orb > i { position: absolute; inset: -8px; border-top: 1px solid var(--ai-cyan); border-right: 1px solid transparent; border-radius: 50%; animation: ai-orbit 5s linear infinite; }
.ai-orb svg { width: 34px; height: 34px; }
@keyframes ai-pulse { 0% { opacity: 0; transform: scale(.8); } 35% { opacity: 1; } 100% { opacity: 0; transform: scale(1.12); } }
@keyframes ai-orbit { to { transform: rotate(360deg); } }
.chat-message { display: grid; grid-template-columns: 30px minmax(0, 1fr); gap: 10px; max-width: 88%; margin-bottom: 18px; }
.chat-message.user { margin-left: auto; grid-template-columns: minmax(0, 1fr) 30px; }
.chat-message.user .message-avatar { grid-column: 2; grid-row: 1; color: var(--text-soft); background: var(--surface-raised); border-color: var(--line); }
.chat-message.user .message-body { grid-column: 1; grid-row: 1; background: rgba(98,189,230,.07); border-color: rgba(98,189,230,.16); }
.message-avatar { display: grid; width: 30px; height: 30px; place-items: center; color: var(--ai-cyan); background: rgba(103,232,249,.07); border: 1px solid rgba(103,232,249,.18); border-radius: 9px; }
.message-avatar svg { width: 15px; height: 15px; }
.message-body { min-width: 0; padding: 12px 14px; background: rgba(169,155,255,.035); border: 1px solid rgba(169,155,255,.14); border-radius: var(--radius-md); }
.message-meta { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 7px; }
.message-meta strong { color: var(--ai-cyan); font-size: 11px; font-weight: 550; }
.message-meta span { color: var(--muted); font-size: 9px; }
.message-body p { color: var(--text); font-size: 13px; line-height: 1.8; white-space: pre-wrap; }
.message-body small { display: block; margin-top: 9px; color: var(--muted); font-size: 9px; }
.thinking { display: flex; align-items: center; gap: 5px; color: var(--text-soft); font-size: 11px; }
.thinking i { width: 5px; height: 5px; background: var(--ai-cyan); border-radius: 50%; animation: thinking 1.2s ease-in-out infinite; }
.thinking i:nth-child(2) { animation-delay: .18s; }
.thinking i:nth-child(3) { animation-delay: .36s; }
.thinking span { margin-left: 5px; }
@keyframes thinking { 50% { opacity: .25; transform: translateY(-2px); } }
.prompt-area { padding: 12px 14px; background: var(--surface-soft); border-top: 1px solid var(--line); }
.prompt-chips { display: flex; gap: 7px; margin-bottom: 10px; overflow-x: auto; }
.prompt-chips button { flex: none; padding: 6px 9px; color: #a9c5d2; font-size: 10px; cursor: pointer; background: rgba(103,232,249,.035); border: 1px solid rgba(103,232,249,.12); border-radius: var(--radius-pill); }
.prompt-chips button:hover:not(:disabled) { color: var(--ai-cyan); border-color: rgba(103,232,249,.3); }
.chat-error { margin-bottom: 9px; padding: 8px 10px; color: var(--amber); font-size: 11px; background: rgba(238,183,93,.06); border: 1px solid rgba(238,183,93,.16); border-radius: var(--radius-sm); }
.question-box { overflow: hidden; background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius-md); }
.question-box:focus-within { border-color: rgba(103,232,249,.38); box-shadow: 0 0 0 3px rgba(103,232,249,.035); }
.question-box textarea { width: 100%; min-height: 74px; padding: 12px; resize: vertical; color: var(--text); background: transparent; border: 0; outline: 0; }
.question-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 10px; border-top: 1px solid var(--line); }
.question-footer > span { color: var(--muted); font-size: 9px; }
.question-footer .btn { min-height: 34px; }
.question-footer svg { width: 14px; }
.chat-boundary { margin-top: 8px; color: var(--muted); font-size: 9px; text-align: center; }
.ai-side { display: grid; grid-template-rows: auto minmax(0, 1fr); gap: 14px; min-width: 0; min-height: 0; }
.data-basis-panel, .workflow-panel { min-width: 0; }
.basis-tag { padding: 3px 7px; color: var(--ai-cyan); font-size: 9px; background: rgba(103,232,249,.06); border: 1px solid rgba(103,232,249,.14); border-radius: var(--radius-xs); }
.basis-content { padding: 14px; }
.basis-site { padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.basis-site span, .basis-site strong, .basis-site small { display: block; }
.basis-site span { color: var(--muted); font-size: 10px; }
.basis-site strong { margin-top: 5px; font-size: 17px; font-weight: 560; }
.basis-site small { margin-top: 4px; color: var(--text-soft); font-size: 10px; }
.basis-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 12px; }
.basis-metrics > div { min-width: 0; padding: 10px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.basis-metrics span, .basis-metrics strong { display: block; }
.basis-metrics span { color: var(--muted); font-size: 9px; }
.basis-metrics strong { margin-top: 5px; font-family: var(--mono); font-size: 14px; font-weight: 550; }
.basis-time { margin-top: 12px; color: var(--text-soft); font-size: 10px; }
.basis-note { margin-top: 8px; padding-top: 10px; color: var(--muted); font-size: 10px; line-height: 1.6; border-top: 1px solid var(--line); }
.ai-workflow { padding: 8px 16px 14px; list-style: none; }
.ai-workflow li { position: relative; display: grid; grid-template-columns: 32px minmax(0, 1fr); gap: 10px; padding: 11px 0; }
.ai-workflow li:not(:last-child)::after { position: absolute; top: 39px; bottom: -5px; left: 15px; width: 1px; content: ''; background: linear-gradient(var(--ai-cyan), var(--line)); opacity: .3; }
.ai-workflow li > span { display: grid; width: 32px; height: 32px; place-items: center; color: var(--ai-cyan); font-family: var(--mono); font-size: 9px; background: rgba(103,232,249,.055); border: 1px solid rgba(103,232,249,.15); border-radius: 50%; }
.ai-workflow strong { font-size: 12px; font-weight: 550; }
.ai-workflow p { margin-top: 4px; color: var(--text-soft); font-size: 10px; line-height: 1.55; }
@media (max-width: 1250px) {
  .ai-capabilities { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ai-workspace { grid-template-columns: minmax(0, 1fr) 290px; }
  .context-secure { display: none; }
}
@media (max-width: 900px) {
  .ai-workspace { grid-template-columns: minmax(0, 1fr); height: auto; }
  .ai-chat-panel { min-height: 680px; }
  .ai-side { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: auto; }
}
@media (max-width: 620px) {
  .ai-capabilities, .ai-side { grid-template-columns: minmax(0, 1fr); }
  .capability-card { padding: 12px; }
  .analysis-context { align-items: stretch; flex-direction: column; }
  .analysis-context .segmented { display: grid; grid-template-columns: repeat(2, 1fr); }
  .analysis-context select { width: 100%; }
  .chat-stream { padding: 14px; }
  .chat-message { max-width: 100%; }
  .message-meta { align-items: flex-start; flex-direction: column; gap: 3px; }
  .question-footer { align-items: stretch; flex-direction: column; }
  .question-footer .btn { width: 100%; }
  .model-status { min-width: 0; }
}
</style>
