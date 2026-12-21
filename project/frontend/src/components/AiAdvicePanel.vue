<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'

import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { AdviceScope } from '@/types/demo'
import { errorText, formatDate } from '@/utils/domain'

const props = defineProps<{ scope: AdviceScope; itemId?: string; source?: string; targetId?: string; quantity?: number; title?: string }>()
const auth = useAuthStore()
const visible = computed(() => ['ADM', 'DISP', 'AI', 'ACC', 'OPS'].includes(auth.role))
const status = ref<Awaited<ReturnType<typeof api.aiStatus>>>()
const result = ref<Awaited<ReturnType<typeof api.aiAdvice>>>()
const loading = ref(false)
const error = ref('')
const statusRequest = new AbortController()
let adviceRequest: AbortController | undefined

function reset() {
  adviceRequest?.abort()
  loading.value = false
  result.value = undefined
  error.value = ''
}

watch(() => [props.scope, props.itemId, props.source, props.targetId, props.quantity], reset)
onMounted(async () => {
  if (!visible.value) return
  try { status.value = await api.aiStatus(statusRequest.signal) } catch { /* 请求建议时显示实际错误 */ }
})
onBeforeUnmount(() => {
  statusRequest.abort()
  adviceRequest?.abort()
})

async function generate() {
  if (loading.value) return
  reset()
  const request = new AbortController()
  adviceRequest = request
  loading.value = true
  try {
    const payload = await api.aiAdvice({ scope: props.scope, item_id: props.itemId, source: props.source, target_id: props.targetId, quantity: props.quantity }, request.signal)
    if (!request.signal.aborted) {
      result.value = payload
      status.value = { configured: true, model: payload.model }
    }
  } catch (reason) {
    if (!request.signal.aborted) error.value = errorText(reason)
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}
</script>

<template>
  <section v-if="visible" class="ai-advice-panel" :aria-label="title || '智能调度研判'" :aria-busy="loading">
    <div class="advice-heading"><strong><Sparkles aria-hidden="true" />{{ title || '智能调度研判' }}</strong>
      <button type="button" class="btn btn-sm" :disabled="loading" @click="generate">{{ loading ? '研判中…' : result ? '重新研判' : '生成调度研判' }}</button>
    </div>
    <p v-if="status && !status.configured && !error" class="advice-meta">{{ status.message }}</p>
    <p v-if="loading" class="advice-meta" role="status">正在生成建议…</p>
    <p v-if="error" class="advice-error" role="alert">{{ error }}</p>
    <div v-if="result" class="advice-result" aria-live="polite">
      <p>{{ result.text }}</p>
      <small>{{ result.model }} · 生成时间 {{ formatDate(result.snapshot_at) }} · 供人工确认</small>
    </div>
  </section>
</template>

<style scoped>
.ai-advice-panel { display: grid; gap: 8px; padding: 12px; min-width: 0; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface-soft); }
.advice-heading, .advice-heading strong { display: flex; align-items: center; gap: 8px; }
.advice-heading { justify-content: space-between; flex-wrap: wrap; }
.advice-heading strong { font-size: 13px; }
.advice-heading svg { width: 15px; height: 15px; color: var(--accent); }
.advice-result, .advice-meta, .advice-error { font-size: 12px; text-wrap: pretty; overflow-wrap: anywhere; }
.advice-meta, .advice-result small { color: var(--text-soft); }
.advice-error { color: var(--red); }
.advice-result p { margin: 0 0 8px; line-height: 1.65; white-space: pre-wrap; }
</style>
