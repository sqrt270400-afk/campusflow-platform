import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '@/services/api'
import type { Role, User } from '@/types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const restoring = ref(false)
  const role = computed(() => String(user.value?.role || '').toUpperCase())
  const isAuthenticated = computed(() => Boolean(user.value))
  const displayName = computed(() => user.value?.display_name || user.value?.name || user.value?.username || '未登录')
  const environment = computed(() => String(user.value?.environment_kind || user.value?.environment || 'TEST').toUpperCase())

  function hasRole(roles?: Array<Role | string>) {
    return !roles?.length || roles.map((item) => String(item).toUpperCase()).includes(role.value)
  }

  async function login(username: string, password: string) {
    const response = await api.login(username, password)
    user.value = response.user
  }

  async function restore() {
    if (user.value || restoring.value) return
    restoring.value = true
    try {
      user.value = await api.me()
    } finally {
      restoring.value = false
    }
  }

  function clear() {
    user.value = null
  }

  async function logout(remote = true) {
    try {
      if (remote) await api.logout()
    } finally {
      clear()
    }
  }

  return { user, role, restoring, isAuthenticated, displayName, environment, hasRole, login, restore, clear, logout }
})