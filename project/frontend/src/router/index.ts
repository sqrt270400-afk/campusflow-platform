import { createRouter, createWebHistory } from 'vue-router'
import type { Role } from '@/types'
import { useAuthStore } from '@/stores/auth'

const allRoles: Role[] = ['ADM', 'DISP', 'AI', 'OPS', 'ACC', 'RO']

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, top: 0 }
    return { top: 0 }
  },
  routes: [
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true, title: '身份认证' } },
    {
      path: '/',
      component: () => import('@/components/AppShell.vue'),
      children: [
        { path: '', redirect: () => useAuthStore().role === 'OPS' ? '/my-workorders' : '/dashboard' },
        { path: 'dashboard', name: 'dashboard', component: () => import('@/views/DashboardView.vue'), meta: { title: '全校调度大屏', roles: allRoles } },
        { path: 'dispatch', name: 'dispatch', component: () => import('@/views/DispatchView.vue'), meta: { title: '调度建议与工单', roles: ['DISP', 'ACC', 'RO'] } },
        { path: 'ai-hub', name: 'ai-hub', component: () => import('@/views/AiHubView.vue'), meta: { title: '智能决策中枢', roles: ['ADM', 'DISP', 'AI', 'ACC', 'OPS'] } },
        { path: 'forecasts', name: 'forecasts', component: () => import('@/views/ForecastView.vue'), meta: { title: '潮汐预测', roles: ['AI', 'DISP', 'RO'] } },
        { path: 'vision', name: 'vision', component: () => import('@/views/VisionView.vue'), meta: { title: '视觉复核', roles: ['AI', 'DISP', 'ACC'] } },
        { path: 'inventory-settings', name: 'inventory-settings', component: () => import('@/views/InventorySettingsView.vue'), meta: { title: '库存与参数', roles: ['ADM', 'DISP'] } },
        { path: 'simulation', name: 'simulation', component: () => import('@/views/SimulationView.vue'), meta: { title: '仿真回放', roles: ['AI', 'DISP', 'ADM', 'RO'] } },
        { path: 'operations', name: 'operations', component: () => import('@/views/OperationsView.vue'), meta: { title: '报表与运行', roles: ['DISP', 'AI', 'OPS', 'ADM', 'ACC'] } },
        { path: 'my-workorders', name: 'my-workorders', component: () => import('@/views/MyWorkordersView.vue'), meta: { title: '我的工单', roles: ['OPS'] } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  document.title = `${String(to.meta.title || '工作台')} · 校园潮汐预测与智能调度平台 V1.0`
  if (!auth.user) {
    try {
      await auth.restore()
    } catch {
      auth.clear()
    }
  }
  if (to.meta.public) {
    return auth.isAuthenticated ? (auth.role === 'OPS' ? '/my-workorders' : '/dashboard') : true
  }
  if (!auth.isAuthenticated) return { path: '/login', query: { redirect: to.fullPath } }
  const roles = to.meta.roles as Role[] | undefined
  if (!auth.hasRole(roles)) return auth.role === 'OPS' ? '/my-workorders' : '/dashboard'
  return true
})

export default router
