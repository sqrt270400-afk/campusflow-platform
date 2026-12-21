<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  source?: unknown
  compact?: boolean
}>()

const source = computed(() => String(props.source || 'NOT_MEASURED').toUpperCase())
const label = computed(() => ({
  REAL: '授权真实',
  SIMULATED: '仿真数据',
  REPLAY: '版本回放',
}[source.value] || '来源未记录'))
</script>

<template>
  <span class="source-tag" :class="[`source-${source.toLowerCase()}`, { compact }]" :title="`数据来源：${label}`">
    <i />{{ label }}
  </span>
</template>
