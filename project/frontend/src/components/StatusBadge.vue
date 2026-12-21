<script setup lang="ts">
import { displayLabel } from '@/utils/domain'
withDefaults(defineProps<{
  label: string
  tone?: 'green' | 'cyan' | 'amber' | 'red' | 'violet' | 'muted'
  dot?: boolean
}>(), { tone: 'muted', dot: true })
</script>

<template>
  <span class="status-badge" :class="`tone-${tone}`"><i v-if="dot" />{{ displayLabel(label) }}</span>
</template>
