<script setup lang="ts">
import { ref, watch } from 'vue'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { errorText, formatDate, workorderStatusLabel } from '@/utils/domain'
import SourceTag from './SourceTag.vue'

type TimelineEvent = {
  kind: 'risk' | 'observation' | 'suggestion' | 'workorder' | 'acceptance' | 'ledger'
  id: string
  event_at: string
  source_label: string
  status: string | null
  event_type: string | null
  quantity: number | null
  before_quantity: number | null
  after_quantity: number | null
  suggestion_id: string | null
  workorder_id: string | null
}

const props = defineProps<{ siteId: string }>()
const auth = useAuthStore()
const items = ref<TimelineEvent[]>([])
const loading = ref(false)
const error = ref('')
const hasMore = ref(false)
const requestVersion = ref(0)
const limit = ref(30)
const labels = { risk: '风险评估', observation: '站点观测', suggestion: '调度建议', workorder: '工单状态', acceptance: '独立验收', ledger: '库存台账' }

watch(() => props.siteId, () => {
  items.value = []
  limit.value = 30
})

watch(() => [props.siteId, limit.value, requestVersion.value] as const, async ([site, size], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loading.value = true
  error.value = ''
  try {
    const result = await api.siteTimeline<{ items: TimelineEvent[]; has_more: boolean }>(site, size, controller.signal)
    if (!controller.signal.aborted) {
      items.value = result.items
      hasMore.value = result.has_more
    }
  } catch (reason) {
    if (!controller.signal.aborted) error.value = errorText(reason)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

function detail(item: TimelineEvent) {
  if (item.kind === 'ledger') return `${item.before_quantity} → ${item.after_quantity} 辆（${Number(item.quantity) > 0 ? '+' : ''}${item.quantity}）`
  if (item.kind === 'workorder') return workorderStatusLabel({ id: item.id, status: item.status ?? undefined })
  if (item.kind === 'acceptance') return `${item.status === 'APPROVE' ? '通过' : '退回补充'} · 实际 ${item.quantity} 辆`
  return [item.event_type, item.status, item.quantity == null ? null : `${item.quantity} 辆`].filter(Boolean).join(' · ')
}
</script>

<template>
  <section class="timeline" aria-label="站点事件时间线" :aria-busy="loading">
    <header><h3>站点事件时间线</h3><button class="btn btn-sm" :disabled="loading" @click="requestVersion++">刷新</button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="loading && !items.length" role="status">读取事件中…</p>
    <p v-else-if="!items.length">暂无可见事件。</p>
    <ol v-if="items.length">
      <li v-for="item in items" :key="`${item.kind}:${item.id}`">
        <div><strong>{{ labels[item.kind] }}</strong><SourceTag :source="item.source_label" compact /></div>
        <p>{{ detail(item) }}</p>
        <time :datetime="item.event_at">{{ formatDate(item.event_at) }}</time>
        <div class="timeline-links">
          <RouterLink v-if="item.suggestion_id" :to="{ path: '/dispatch', query: { suggestion: item.suggestion_id } }">调度建议</RouterLink>
          <RouterLink v-if="item.workorder_id" :to="{ path: auth.role === 'OPS' ? '/my-workorders' : '/dispatch', query: { tab: 'workorders', order: item.workorder_id } }">工单详情</RouterLink>
          <RouterLink v-if="item.kind === 'observation'" :to="{ path: '/vision', query: { observation: item.id } }">观测档案</RouterLink>
        </div>
      </li>
    </ol>
    <button v-if="hasMore && limit < 100" class="btn btn-sm" :disabled="loading" @click="limit = Math.min(limit + 30, 100)">查看更多事件</button>
    <p v-else-if="hasMore">此处最多显示最近 100 条事件。</p>
  </section>
</template>

<style scoped>
.timeline header, .timeline li > div { display: flex; align-items: center; gap: 8px; }
.timeline header { justify-content: space-between; }
.timeline h3 { font-size: 14px; }
.timeline ol { list-style: none; padding: 0; margin: 10px 0; }
.timeline li { padding: 9px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.timeline p { margin-top: 3px; color: var(--text-soft); font-size: 13px; }
.timeline time { color: var(--muted); font-size: 11px; }
.timeline-links a { color: var(--accent); font-size: 12px; text-decoration: underline; padding-block: 5px; }
</style>
