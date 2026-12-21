<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{
  value: number | null | undefined
  duration?: number
  placeholder?: string
}>(), { duration: 240, placeholder: '—' })

const display = ref(props.value === null || props.value === undefined ? props.placeholder : String(Math.round(props.value)))
let frame: number | undefined


function stopMotion() {
  if (frame !== undefined) cancelAnimationFrame(frame)
  frame = undefined
  display.value = props.value == null ? props.placeholder : String(Math.round(props.value))
}

function animateTo(target: number) {
  if (frame !== undefined) cancelAnimationFrame(frame)
  const current = Number(display.value)
  const from = Number.isFinite(current) ? current : target
  if (document.hidden || from === target) {
    display.value = String(Math.round(target))
    return
  }
  const started = performance.now()
  const step = (now: number) => {
    const progress = Math.min(1, (now - started) / props.duration)
    const eased = 1 - Math.pow(1 - progress, 3)
    display.value = String(Math.round(from + (target - from) * eased))
    if (progress < 1) frame = requestAnimationFrame(step)
    else frame = undefined
  }
  frame = requestAnimationFrame(step)
}

watch(() => props.value, (value) => {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    if (frame !== undefined) cancelAnimationFrame(frame)
    frame = undefined
    display.value = props.placeholder
    return
  }
  animateTo(Number(value))
}, { immediate: true })

onMounted(() => {
  document.addEventListener('visibilitychange', stopMotion)
})
onBeforeUnmount(() => {
  stopMotion()
  document.removeEventListener('visibilitychange', stopMotion)
})
</script>

<template>
  <span class="animated-number">{{ display }}</span>
</template>

<style scoped>
.animated-number { font-variant-numeric: tabular-nums; }
</style>
