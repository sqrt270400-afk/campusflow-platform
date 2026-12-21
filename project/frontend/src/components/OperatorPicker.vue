<script setup lang="ts">
import { computed, useId } from 'vue'
import type { ManualOperator } from '@/types/demo'

const props = defineProps<{ operators: ManualOperator[]; quantity: number; loading?: boolean; disabled?: boolean }>()
const model = defineModel<string>({ required: true })
const helpId = useId()
const hasEligible = computed(() => props.operators.some((operator) => operator.capacity >= props.quantity))
</script>

<template>
  <div class="operator-picker">
    <el-select v-model="model" filterable clearable :disabled="disabled || loading" :loading="loading" :aria-describedby="helpId" placeholder="搜索姓名或账号" no-match-text="没有匹配的运维人员" no-data-text="无启用的运维人员">
      <el-option v-for="operator in operators" :key="operator.id" :value="String(operator.id)" :disabled="operator.capacity < quantity"
        :label="`${operator.display_name || operator.username}（${operator.username}） · ${operator.capacity} 辆${operator.capacity < quantity ? ' · 能力不足' : ''}`" />
    </el-select>
    <small :id="helpId">{{ loading ? '正在读取人员选项…' : hasEligible ? `本单要求可承接 ${quantity} 辆` : '当前无满足数量要求的启用运维人员' }}</small>
  </div>
</template>

<style scoped>
.operator-picker, .operator-picker :deep(.el-select) { width: 100%; }
.operator-picker small { display: block; margin-top: 5px; color: var(--muted); font-size: 12px; line-height: 1.4; }
</style>
