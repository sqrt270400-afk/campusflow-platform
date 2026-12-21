<script setup lang="ts">
import { AlertCircle, Inbox, RefreshCw } from 'lucide-vue-next'

withDefaults(defineProps<{
  loading?: boolean
  error?: string
  empty?: boolean
  emptyTitle?: string
  emptyText?: string
}>(), {
  loading: false,
  error: '',
  empty: false,
  emptyTitle: '暂无数据',
  emptyText: '当前筛选条件下，API 未返回可展示的记录。',
})

defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="loading" class="state-wrap"><div class="loading-line" /><div class="empty-state"><RefreshCw class="spin" /><strong>正在读取业务数据</strong><p>等待 API 返回，不预填演示结果。</p></div></div>
  <div v-else-if="error" class="error-banner"><AlertCircle /><span>{{ error }}</span><button class="btn btn-sm" @click="$emit('retry')"><RefreshCw />重试</button></div>
  <div v-else-if="empty" class="empty-state"><Inbox /><strong>{{ emptyTitle }}</strong><p>{{ emptyText }}</p></div>
  <slot v-else />
</template>

<style scoped>
.state-wrap { min-height: 180px; }
.spin { animation: rotate 1.4s linear infinite; }
@keyframes rotate { to { transform: rotate(360deg); } }
</style>