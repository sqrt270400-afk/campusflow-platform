<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Braces, ChevronDown, ChevronRight } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  value: unknown
  title?: string
  open?: boolean
}>(), { title: '结构化记录', open: false })

const expanded = ref(props.open)
const trigger = ref<HTMLButtonElement>()
const popup = ref<HTMLElement>()
const popupId = `json-popover-${Math.random().toString(36).slice(2, 10)}`
const popupStyle = ref<Record<string, string>>({})
const text = computed(() => {
  try {
    return JSON.stringify(props.value ?? {}, null, 2)
  } catch {
    return String(props.value)
  }
})

function updatePosition() {
  const rect = trigger.value?.getBoundingClientRect()
  if (!rect) return
  const width = Math.min(Math.max(rect.width, 320), 560, window.innerWidth - 24)
  const left = Math.min(Math.max(12, rect.left), window.innerWidth - width - 12)
  const below = Math.max(80, window.innerHeight - rect.bottom - 18)
  const above = Math.max(80, rect.top - 18)
  const downward = below >= 180 || below >= above
  popupStyle.value = {
    left: `${left}px`,
    width: `${width}px`,
    top: downward ? `${rect.bottom + 6}px` : 'auto',
    bottom: downward ? 'auto' : `${window.innerHeight - rect.top + 6}px`,
    maxHeight: `${Math.min(340, downward ? below : above)}px`,
  }
}

function onDocumentPointerDown(event: PointerEvent) {
  const target = event.target as Node
  if (trigger.value?.contains(target) || popup.value?.contains(target)) return
  expanded.value = false
}

function onDocumentKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  expanded.value = false
  trigger.value?.focus()
}

function removeListeners() {
  document.removeEventListener('pointerdown', onDocumentPointerDown)
  document.removeEventListener('keydown', onDocumentKeydown)
  window.removeEventListener('resize', updatePosition)
  window.removeEventListener('scroll', updatePosition, true)
}

watch(expanded, async (open) => {
  removeListeners()
  if (!open) return
  await nextTick()
  updatePosition()
  document.addEventListener('pointerdown', onDocumentPointerDown)
  document.addEventListener('keydown', onDocumentKeydown)
  window.addEventListener('resize', updatePosition)
  window.addEventListener('scroll', updatePosition, true)
}, { immediate: true })

watch(() => props.open, (value) => {
  expanded.value = value
})

onBeforeUnmount(removeListeners)
</script>

<template>
  <div class="json-block">
    <button ref="trigger" type="button" :aria-expanded="expanded" :aria-controls="popupId" @click="expanded = !expanded"><Braces />{{ title }}<ChevronDown v-if="expanded" /><ChevronRight v-else /></button>
    <Teleport to="body">
      <Transition name="json-popover">
        <pre v-if="expanded" :id="popupId" ref="popup" class="json-popover" :style="popupStyle" role="region" :aria-label="`${title}展开内容`">{{ text }}</pre>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.json-block { overflow: hidden; border: 1px solid var(--line); border-radius: 5px; }
button { display: flex; align-items: center; gap: 7px; width: 100%; padding: 9px 11px; color: var(--text-soft); font-size: 10px; text-align: left; cursor: pointer; background: var(--surface-soft); border: 0; }
button svg { width: 12px; }
button svg:last-child { margin-left: auto; }
.json-popover { position: fixed; z-index: 3000; margin: 0; padding: 12px; overflow: auto; color: var(--text-soft); font-family: var(--mono); font-size: 9px; line-height: 1.65; white-space: pre-wrap; word-break: break-word; background: var(--surface-raised); border: 1px solid var(--line-strong); border-radius: var(--radius-md); box-shadow: var(--raised-shadow); }
.json-popover-enter-active, .json-popover-leave-active { transition: opacity var(--motion-fast) var(--ease-out), transform var(--motion-fast) var(--ease-out); }
.json-popover-enter-from, .json-popover-leave-to { opacity: 0; transform: translateY(-5px); }
</style>