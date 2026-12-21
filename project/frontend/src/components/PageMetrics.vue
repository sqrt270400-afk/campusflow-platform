<script setup lang="ts">
import type { Component } from 'vue'
import AnimatedNumber from './AnimatedNumber.vue'

defineProps<{
  label: string
  items: Array<{ label: string; value: number | string | null; unit?: string; note?: string; icon?: Component; tone?: string }>
}>()
</script>

<template>
  <dl class="page-metrics" :aria-label="label">
    <div v-for="item in items" :key="item.label" class="page-metric" :data-tone="item.tone">
      <dt><component :is="item.icon" v-if="item.icon" aria-hidden="true" />{{ item.label }}</dt>
      <dd>
        <AnimatedNumber v-if="typeof item.value === 'number'" :value="item.value" />
        <strong v-else>{{ item.value ?? '—' }}</strong>
        <span v-if="item.unit && item.value !== null" class="metric-unit">{{ item.unit }}</span>
      </dd>
      <dd v-if="item.note" class="metric-note">{{ item.note }}</dd>
    </div>
  </dl>
</template>

<style scoped>
.page-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr)); gap: 9px; margin: 0 0 16px; }
.page-metric { --metric-ink: var(--cyan); position: relative; min-width: 0; display: grid; align-content: start; gap: 4px; min-height: 73px; padding: 10px 13px; border: 1px solid var(--instrument-line); border-radius: var(--radius-xs); background: var(--scan-texture), linear-gradient(125deg, #10293b, #0b1927 70%); }
.page-metric::before, .page-metric::after { position: absolute; content: ''; pointer-events: none; }
.page-metric::before { top: 0; right: 7px; width: 22px; height: 5px; background: var(--trace-stripes); opacity: .65; }
.page-metric::after { top: -1px; left: 11px; width: 36px; height: 3px; background: var(--metric-ink); clip-path: polygon(0 0, 100% 0, calc(100% - 4px) 100%, 0 100%); }
.page-metric[data-tone="warn"] { --metric-ink: var(--amber); }
.page-metric[data-tone="good"] { --metric-ink: var(--accent); }
.page-metric dt { display: flex; align-items: center; gap: 6px; color: var(--text-soft); font-size: 12px; }
.page-metric dt svg { width: 15px; height: 15px; color: var(--metric-ink); flex: none; }
.page-metric dd { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px; margin: 0; color: var(--metric-ink); font: 650 clamp(19px, 2vw, 27px)/1.12 var(--mono); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.page-metric strong { font: inherit; }
.page-metric .metric-unit, .page-metric .metric-note { color: var(--muted); font: 11px/1.3 var(--font-ui); }
@media (max-width: 560px) {
  .page-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .page-metric { min-height: 65px; padding: 8px 10px; }
}
</style>
