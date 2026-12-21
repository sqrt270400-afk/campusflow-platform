<script setup lang="ts">
import { computed } from 'vue'
import { api } from '@/services/api'
import { asRecord, asText, formatDate } from '@/utils/domain'

const props = defineProps<{ orderId: string | number; evidence: unknown; canViewPhotos: boolean }>()
const entries = computed(() => (Array.isArray(props.evidence) ? props.evidence : []).map((value) => {
  const item = asRecord(value)
  const expires = typeof item.expires_at === 'string' ? item.expires_at : ''
  return {
    name: asText(item.name ?? value),
    id: typeof item.attachment_id === 'string' ? item.attachment_id : '',
    expires,
    expired: Boolean(expires) && Date.parse(expires) <= Date.now(),
  }
}))
</script>

<template>
  <ul v-if="entries.length" class="evidence-list" aria-label="完成凭证">
    <li v-for="(item, index) in entries" :key="item.id || index">
      <a v-if="item.id && canViewPhotos && !item.expired" :href="api.workorderAttachmentUrl(orderId, item.id)" target="_blank" rel="noopener">
        查看{{ item.name }}（新标签页）
      </a>
      <span v-else>{{ item.name }}</span>
      <span v-if="!item.id">登记名称</span>
      <span v-else-if="item.expired">图片已过期</span>
      <span v-else-if="!canViewPhotos">限授权角色查看图片</span>
      <span v-else-if="item.expires">留存至 {{ formatDate(item.expires) }}</span>
    </li>
  </ul>
  <p v-else>本版本暂无凭证。</p>
</template>

<style scoped>
.evidence-list { margin: 6px 0; padding-inline-start: 18px; }
li { margin-block: 4px; overflow-wrap: anywhere; }
li span + span, li a + span { margin-inline-start: 8px; color: var(--text-soft); font-size: 12px; }
a { color: var(--accent); text-decoration: underline; }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
</style>
