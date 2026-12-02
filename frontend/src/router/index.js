import { nextTick } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'

import { pageLoading } from '../composables/usePageLoading'
import { useAuth } from '../composables/useAuth'
import { useUi } from '../composables/useUi'
import { createChunkRecovery } from './chunkRecovery'



const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('../features/accounts/views/LoginView.vue'), meta: { standalone: true, public: true } },
    { path: '/account', component: () => import('../features/accounts/views/AccountView.vue'), meta: { title: '我的账号' } },
    { path: '/users', component: () => import('../features/accounts/views/UsersView.vue'), meta: { title: '用户管理', admin: true } },
    { path: '/', redirect: '/outsourcing' },
    {
      path: '/outsourcing',
      name: 'outsourcing',
      component: () => import('../features/outsourcing/views/OutsourcingHomeView.vue'),
      meta: {
        module: 'outsourcing',
        title: '委外进度',
        icon: 'DataAnalysis',
        caption: '批次与工序看板',
        description: '追踪委外加工批次漏斗、工序任务进度、原材收发与交期风险。',
      },
    },
    {
      path: '/outsourcing/ingots',
      name: 'outsourcing-ingots',
      component: () => import('../features/outsourcing/views/OutsourcingTraceView.vue'),
      meta: {
        module: 'outsourcing',
        title: '加工跟踪',
        icon: 'Connection',
        caption: '锭号全链路溯源',
        description: '按材料编号查看当前工序、受托工厂与照片履历，跟进材料分派和流转。',
      },
    },
    {
      path: '/temp/photo-report',
      name: 'temporary-photo-report',
      redirect: '/outsourcing',
    },
    {
      path: '/outsourcing/report',
      name: 'outsourcing-report',
      redirect: '/outsourcing',
    },
    {
      path: '/credentials',
      name: 'credentials',
      component: () => import('../features/outsourcing/views/CredentialsView.vue'),
      meta: {
        admin: true,
        title: '凭据配置',
        icon: 'Key',
        caption: '模型密钥',
        description: '管理 DeepSeek API Key 与推理模型切换。',
      },
    },
  ],
})

let finishNavigation = () => {}
const chunkRecovery = createChunkRecovery({
  getStorage: () => window.sessionStorage,
  reload: href => {
    // 懒加载失败时路由尚未切换，先保留目标地址，再读取最新入口文件。
    window.history.replaceState(window.history.state, '', href)
    window.location.reload()
  },
})
router.beforeEach(async to => {
  const { state, loadSession, isAdmin, canWrite, canAccess, homeRoute } = useAuth()
  try { await loadSession() }
  catch {
    state.user = null
    if (to.name !== 'login') return { name: 'login' }
    return true
  }
  if (!state.user && !to.meta.public) return { name: 'login', query: { redirect: to.fullPath } }
  if (state.user?.must_change_password && to.path !== '/account') return '/account'
  if (state.user && to.name === 'login') return homeRoute.value
  if ((to.meta.admin && !isAdmin.value) || (to.meta.write && !canWrite.value)) return homeRoute.value
  if (to.meta.module && !canAccess(to.meta.module)) return homeRoute.value
  return true
})
window.addEventListener('session-expired', () => {
  const { state } = useAuth()
  state.user = null
  try { sessionStorage.removeItem('outsourcing-pdf-import') } catch { /* 存储可禁用。 */ }
  if (router.currentRoute.value.name !== 'login') router.replace({ name: 'login', query: { redirect: router.currentRoute.value.fullPath } })
})
router.beforeResolve((to, from, next) => {
  finishNavigation()
  finishNavigation = pageLoading.start()
  next()
})
router.afterEach((to, _from, failure) => {
  if (!failure) chunkRecovery.loaded(to.fullPath)
  nextTick(() => finishNavigation())
})
router.onError((error, to) => {
  finishNavigation()
  if (to && chunkRecovery.recover(error, to.fullPath, router.resolve(to).href)) return
  useUi().notify('页面加载失败，请刷新页面后重试。', 'error')
})

export default router
