import { computed, reactive } from 'vue'
import api from '../api/client'

const state = reactive({ user: null, loaded: false, setupRequired: false, setupAllowed: false })
let loading = null

function clearPrivateDraft() {
  try { sessionStorage.removeItem('outsourcing-pdf-import') } catch { /* 存储不可用时不保留草稿。 */ }
}

async function loadSession() {
  if (loading) return loading
  loading = api.get('/auth/session/').then(({ data }) => {
    try {
      const previous = sessionStorage.getItem('auth-user-id')
      if (previous && previous !== String(data.user?.id || '')) clearPrivateDraft()
      sessionStorage.setItem('auth-user-id', String(data.user?.id || ''))
    } catch { /* 浏览器可能禁用存储。 */ }
    state.user = data.user
    state.setupRequired = data.setup_required
    state.setupAllowed = data.setup_allowed
    state.loaded = true
    return data.user
  }).finally(() => { loading = null })
  return loading
}

async function signIn(form, setup = false) {
  const { data } = await api.post(setup ? '/auth/setup/' : '/auth/login/', form)
  clearPrivateDraft()
  state.user = data.user
  try { sessionStorage.setItem('auth-user-id', String(data.user.id)) } catch { /* 可禁用浏览器存储。 */ }
  state.setupRequired = false
  state.loaded = true
}

async function signOut() {
  await api.post('/auth/logout/', {})
  state.user = null
  clearPrivateDraft()
}

export function useAuth() {
  const canAccess = module => !!state.user && (state.user.role === 'admin' || state.user.modules?.includes(module))
  const homeRoute = computed(() => canAccess('outsourcing') ? '/outsourcing' : '/account')
  return { state, loadSession, signIn, signOut, canAccess, homeRoute,
    isAdmin: computed(() => state.user?.role === 'admin'),
    canWrite: computed(() => ['admin', 'operator'].includes(state.user?.role)),
  }
}
