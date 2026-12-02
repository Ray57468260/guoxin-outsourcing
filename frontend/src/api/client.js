import axios from 'axios'
import { trackPageRequests } from '../composables/usePageLoading'


const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
  xsrfCookieName: 'csrftoken',
  xsrfHeaderName: 'X-CSRFToken',
})

trackPageRequests(api)

api.interceptors.response.use(response => response, error => {
  if (error?.response?.data?.code === 'not_authenticated') {
    window.dispatchEvent(new Event('session-expired'))
  }
  return Promise.reject(error)
})

export function csrfHeaders() {
  const cookie = document.cookie.split('; ').find(value => value.startsWith('csrftoken='))
  return cookie ? { 'X-CSRFToken': decodeURIComponent(cookie.slice('csrftoken='.length)) } : {}
}

export function apiErrorMessage(error, fallback = '操作失败，请稍后重试。') {
  const data = error?.response?.data
  if (typeof data?.detail === 'string') return data.detail
  if (data && typeof data === 'object') {
    const first = Object.values(data)[0]
    if (Array.isArray(first)) return first[0]
    if (typeof first === 'string') return first
  }
  return error?.message || fallback
}

export default api
