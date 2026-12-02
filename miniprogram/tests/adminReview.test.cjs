const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function source(file) { return fs.readFileSync(path.join(__dirname, '..', file), 'utf8') }
function transport() {
  let base = 'https://review.example.test'
  const calls = []
  const wx = { request(options) { calls.push(options) }, downloadFile(options) { calls.push(options) } }
  const context = { module: { exports: {} }, require: () => ({ serverBase: () => base }), wx }
  vm.runInNewContext(source('utils/adminApi.js'), context)
  return { api: context.module.exports, calls, changeBase(value) { base = value } }
}

test('管理端在内存中保留会话，登录与后续请求携带CSRF，切服务器不携带原会话', async () => {
  const { api, calls, changeBase } = transport()
  let promise = api.request('/auth/session/')
  calls[0].success({ statusCode: 200, cookies: ['csrftoken=test-csrf; Path=/'], data: { csrf_token: 'masked-csrf' } })
  await promise
  promise = api.request('/auth/login/', { method: 'POST', data: { username: 'admin' } })
  assert.equal(calls[1].header['X-CSRFToken'], 'masked-csrf')
  assert.match(calls[1].header.Cookie, /csrftoken=test-csrf/)
  assert.equal(calls[1].header.Origin, 'https://review.example.test')
  calls[1].success({ statusCode: 200, cookies: ['sessionid=test-session; HttpOnly', 'csrftoken=rotated; Path=/'], data: { csrf_token: 'rotated-masked' } })
  await promise
  promise = api.request('/outsourcing/photo-reviews/')
  assert.match(calls[2].header.Cookie, /sessionid=test-session/)
  assert.equal(calls[2].header['X-CSRFToken'], 'rotated-masked')
  calls[2].success({ statusCode: 200, data: { results: [] } })
  await promise
  promise = api.photo('/api/outsourcing/captures/example/photos/watermark/')
  assert.match(calls[3].header.Cookie, /sessionid=test-session/)
  calls[3].success({ statusCode: 200, tempFilePath: '/tmp/photo' })
  assert.equal(await promise, '/tmp/photo')
  await assert.rejects(api.photo('https://untrusted.example.test/photo'), /重新登录/)
  changeBase('https://other.example.test')
  promise = api.request('/auth/session/')
  assert.equal(calls[4].header.Cookie, '')
  assert.equal(calls[4].header['X-CSRFToken'], '')
  calls[4].success({ statusCode: 200, data: {} })
  await promise
})

function pageHarness(api) {
  let page
  const wx = { showToast() {}, pageScrollTo(options) { wx.scrollTop = options.scrollTop }, showModal(options) { wx.modal = options }, scanCode(options) { wx.scan = options }, navigateTo(options) { wx.navigation = options; options.success() } }
  vm.runInNewContext(source('pages/admin/admin.js'), { require: name => name.includes('adminApi') ? api : require('../utils/' + name.split('/').pop()), Page(config) { page = config }, wx })
  page.data = JSON.parse(JSON.stringify(page.data))
  page.setData = (updates, callback) => {
    for (const [key, value] of Object.entries(updates)) {
      const parts = key.replace(/\[(\d+)\]/g, '.$1').split('.')
      const last = parts.pop()
      let target = page.data
      for (const part of parts) target = target[part]
      target[last] = value
    }
    if (callback) callback()
  }
  return { page, wx }
}

test('未登录时获取图形验证码，缺少验证码不会尝试登录', async () => {
  const calls = []
  const { page } = pageHarness({ request: async url => {
    calls.push(url)
    return url === '/auth/session/' ? { user: null } : { captcha_id: 'challenge-1', image: 'data:image/png;base64,first' }
  } })
  await page.restore()
  assert.deepEqual(calls, ['/auth/session/', '/auth/captcha/'])
  assert.equal(page.data.captchaId, 'challenge-1')
  page.data.username = 'admin'
  page.data.password = require('node:crypto').randomBytes(24).toString('hex')
  await page.login()
  assert.match(page.data.error, /图形验证码/)
  assert.equal(calls.length, 2)
})

test('登录携带验证码；失败后换图并清空答案和密码', async () => {
  const calls = []
  const { page } = pageHarness({ request: async (url, options) => {
    calls.push({ url, options })
    if (url === '/auth/login/') throw Object.assign(new Error('验证码错误或已过期'), { statusCode: 400 })
    if (url === '/auth/captcha/') return { captcha_id: 'challenge-new', image: 'data:image/png;base64,new' }
    return {}
  } })
  Object.assign(page.data, { username: 'admin', password: require('node:crypto').randomBytes(24).toString('hex'), captchaId: 'challenge-old', captchaAnswer: ' a2b3c ' })
  await page.login()
  assert.equal(calls[1].options.data.captcha_id, 'challenge-old')
  assert.equal(calls[1].options.data.captcha_answer, 'a2b3c')
  assert.equal(page.data.captchaId, 'challenge-new')
  assert.equal(page.data.password, '')
  assert.equal(page.data.captchaAnswer, '')
  assert.match(page.data.error, /验证码错误/)
  assert.equal(page.data.busy, false)
})

test('换图请求不会并发，加载失败可重试且不能使用旧验证码', async () => {
  let reject, count = 0
  const { page } = pageHarness({ request: () => { count++; return new Promise((resolve, fail) => { reject = fail }) } })
  Object.assign(page.data, { captchaId: 'old', captchaImage: 'old-image', captchaAnswer: 'OLD' })
  const refreshing = page.refreshCaptcha()
  await page.refreshCaptcha()
  assert.equal(count, 1)
  assert.equal(page.data.captchaId, '')
  reject(new Error('验证码加载失败'))
  await refreshing
  assert.equal(page.data.busy, false)
  assert.equal(page.data.captchaImage, '')
  assert.match(page.data.error, /验证码加载失败/)
})

test('正确登录后进入工作台并清理验证码；退出时重新获取验证码', async () => {
  let clears = 0
  const { page } = pageHarness({ clearSession() { clears++ }, request: async url => {
    if (url === '/auth/login/') return { user: { role: 'admin', username: 'admin' } }
    if (url === '/auth/captcha/') return { captcha_id: 'after-logout', image: 'data:image/png;base64,next' }
    if (url === '/outsourcing/workspace/') return { orders: [], ingots: [] }
    return {}
  } })
  Object.assign(page.data, { username: 'admin', password: require('node:crypto').randomBytes(24).toString('hex'), captchaId: 'before-login', captchaAnswer: 'A2B3C' })
  await page.login()
  assert.equal(page.data.user.role, 'admin')
  assert.equal(page.data.captchaId, '')
  assert.equal(page.data.password, '')
  await page.logout()
  assert.equal(clears, 1)
  assert.equal(page.data.user, null)
  assert.equal(page.data.captchaId, 'after-logout')
})

test('管理页已注册且首页导航失败会提示重新编译', () => {
  const app = JSON.parse(source('app.json'))
  assert.ok(app.pages.includes('pages/admin/admin'))
  let page, toast
  vm.runInNewContext(source('pages/scan/scan.js'), {
    require: () => ({}), Page(config) { page = config },
    wx: { navigateTo(options) { assert.equal(options.url, '/pages/admin/admin'); options.fail() }, showToast(options) { toast = options.title } },
  })
  page.openAdmin()
  assert.match(toast, /重新编译/)
})

test('业务人员不能进入管理端，未确认前不发确认请求', async () => {
  let requests = 0, cleared = false
  const { page, wx } = pageHarness({ request() { requests++; return Promise.resolve({ results: [] }) }, clearSession() { cleared = true } })
  await assert.rejects(page.acceptUser({ role: 'operator' }), /仅管理员/)
  assert.equal(cleared, true)
  assert.equal(page.data.user, null)
  page.data.review = { id: 1, can_confirm: true }
  page.confirm()
  assert.equal(wx.modal, undefined)
  assert.equal(requests, 0)
})

test('修改识别表格后须重新勾选，确认发送人工修订值和审核版本', async () => {
  const calls = []
  const { page, wx } = pageHarness({ request(url, options) { calls.push({ url, options }); return Promise.resolve({ results: [], page: 1, has_more: false }) } })
  page.data.review = { id: 7, can_confirm: true, fields: [{ key: 'surface_quality', value: 'AI原值' }], revision: 'snapshot', output_weight: '100', performed_at: '2026-11-01' }
  page.data.checked = true
  page.fieldInput({ currentTarget: { dataset: { index: 0 } }, detail: { value: '人工修订' } })
  assert.equal(page.data.checked, false)
  page.check({ detail: { value: ['confirmed'] } })
  page.confirm()
  assert.equal(calls.length, 0)
  wx.modal.success({ confirm: true })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls[0].options.data.values.surface_quality, '人工修订')
  assert.equal(calls[0].options.data.revision, 'snapshot')
  assert.equal(calls[0].options.data.confirm, true)
  assert.equal(calls[0].options.data.performed_at, '2026-11-01')
  assert.equal(page.data.review, null)
})

test('管理端逐张识别，已识别图片不重复调用', async () => {
  const calls = []
  const review = { id: 7, photos: [{ capture_id: 'a', recognized: true, urls: [] }, { capture_id: 'b', recognized: false, urls: [] }] }
  const { page } = pageHarness({ request(url, options) {
    calls.push(options.data)
    return Promise.resolve({ ...review, photos: review.photos.map(photo => ({ ...photo, recognized: true })) })
  } })
  page.data.review = review
  await page.recognize()
  assert.equal(calls.length, 1)
  assert.equal(calls[0].capture_id, 'b')
  assert.equal(page.data.checked, false)
})

test('识别值与核实值分别保存，多张照片冲突仍能逐项对照', async () => {
  const { page } = pageHarness({ photo: async () => '/tmp/photo' })
  await page.showReview({ fields: [{ key: 'diameter_mm', value: '19' }], photos: [
    { urls: [], fields: { diameter_mm: '20' } }, { urls: [], fields: { diameter_mm: '18' } },
  ], output_weight: '4.79', performed_at: '' })
  assert.deepEqual(page.data.review.fields[0].recognizedValues.map(item => item.value), ['20', '18'])
  assert.equal(page.data.review.fields[0].value, '19')
  page.fieldInput({ currentTarget: { dataset: { index: 0 } }, detail: { value: '18.5' } })
  assert.equal(page.data.review.fields[0].value, '18.5')
  assert.equal(page.data.review.fields[0].recognizedValues[0].value, '20')
  assert.equal(page.data.review.performedDate, '')
  assert.equal(page.data.review.performed_at, '')
})

test('历史时间戳回填上海日期，显示和提交均只保留日期', async () => {
  const { page } = pageHarness({})
  await page.showReview({ fields: [], photos: [{ urls: [], fields: { measured_at: '2026-11-03T23:30:00Z' } }], performed_at: '2026-11-03T23:30:00Z' })
  assert.equal(page.data.review.performedDate, '2026-11-04')
  assert.equal(page.data.review.performed_at, '2026-11-04')
  assert.equal(page.data.review.recognizedDates[0].value, '2026-11-04')
  page.data.checked = true
  page.setPerformedDate({ detail: { value: '2026-11-02' } })
  assert.equal(page.data.review.performed_at, '2026-11-02')
  assert.equal(page.data.checked, false)
  page.data.review.confirmed = true
  page.setPerformedDate({ detail: { value: '2026-11-01' } })
  assert.equal(page.data.review.performed_at, '2026-11-02')
})

test('缺失日期拦截确认；识别重量按原单位换算并保留人工值', async () => {
  const { page, wx } = pageHarness({})
  await page.showReview({ fields: [], can_confirm: true, output_weight: '4.79', performed_at: '', photos: [
    { urls: [], fields: { weight_reading: '4800', weight_unit: 'g', weight_basis: 'net' } },
  ] })
  assert.equal(page.data.review.recognizedWeights[0].value, '4.8')
  assert.equal(page.data.review.output_weight, '4.79')
  assert.equal(page.data.review.performed_at, '')
  page.data.checked = true
  page.confirm()
  assert.equal(wx.modal, undefined)
  assert.match(page.data.error, /选择实际加工日期/)
  page.setPerformedDate({ detail: { value: '2026-11-04' } })
  assert.equal(page.data.review.performed_at, '2026-11-04')
})

test('管理列表来自工作台材料，完工且无上传记录也展示完整路线', async () => {
  const route = Array.from({ length: 6 }, (_, index) => ({ sequence: index + 1, status: '已完成', review_id: null }))
  const { page, wx } = pageHarness({
    request: async url => {
      assert.equal(url, '/outsourcing/workspace/')
      return { orders: [{ id: 'order1', code: 'ORDER-1', steps: Array(6).fill('hot-rolling') }],
        ingots: [{ id: 'ingot1', order_id: 'order1', code: 'GX-VAR-26-226', status: 'completed', completed_steps: 6, process_route: route }] }
    },
    photo: async () => '/tmp/photo',
  })
  await page.fetchQueue(1)
  assert.equal(page.data.items.length, 1)
  page.toggleOrder({ currentTarget: { dataset: { id: 'order1' } } })
  assert.equal(page.data.items[0].steps.length, 6)
  page.toggleStep({ currentTarget: { dataset: { id: 'order1:6' } } })
  assert.equal(page.data.items[0].steps[5].materials[0].id, 'ingot1')
  page.openMaterial({ currentTarget: { dataset: { id: 'ingot1' } } })
  assert.equal(page.data.material.route.length, 6)
  assert.equal(page.data.material.completed, true)
  page.openStep({ currentTarget: { dataset: { sequence: 6 } } })
  assert.equal(wx.navigation.url, '/pages/process-edit/process-edit?ingot=ingot1&sequence=6')

  await page.showReview({
    fields: [],
    photos: [{ urls: [], recognized: true }, { urls: [], recognized: false }],
    output_weight: '',
    performed_at: '',
  })
  assert.equal(page.data.review.recognizedCount, 1)
  assert.equal(page.data.review.pendingCount, 1)
})

test('历史审核表不重复推进，编辑入口返回后刷新实际工序资料', async () => {
  const { page, wx } = pageHarness({})
  await page.showReview({ id: 1, is_current_step: false, can_confirm: false,
    confirm_block_reason: '该材料已完成全部 6 道工序。',
    fields: [{ key: 'diameter_mm', value: '20' }], output_weight: '4.79', performed_at: '2026-11-04',
    photos: [{ urls: [], recognized: true }],
  })
  assert.equal(page.data.review.statusText, '进度已变化')
  assert.equal(page.data.review.readOnly, true)
  assert.match(page.data.review.confirm_block_reason, /已完成全部/)
  page.fieldInput({ currentTarget: { dataset: { index: 0 } }, detail: { value: '10' } })
  page.reviewInput({ currentTarget: { dataset: { key: 'output_weight' } }, detail: { value: '10' } })
  page.setPerformedDate({ detail: { value: '2026-11-01' } })
  page.check({ detail: { value: ['confirmed'] } })
  await page.recognize()
  page.confirm()
  assert.equal(page.data.review.fields[0].value, '20')
  assert.equal(page.data.review.output_weight, '4.79')
  assert.equal(page.data.review.performed_at, '2026-11-04')
  assert.equal(page.data.checked, false)
  assert.equal(wx.modal, undefined)
  assert.equal(page.data.error, '')
  page.data.review.ingot_id = 'material-1'
  page.data.review.sequence = 1
  page.editProcess()
  assert.equal(wx.navigation.url, '/pages/process-edit/process-edit?ingot=material-1&sequence=1')
  let refreshed = 0
  page.reloadReview = () => { refreshed++ }
  page.onShow()
  assert.equal(refreshed, 1)
  page.onShow()
  assert.equal(refreshed, 1)
})

function treeWorkspace() {
  return { processes: { 'hot-rolling': '热轧' },
    orders: [{ id: 'o1', code: 'ORDER-1', steps: ['hot-rolling', 'hot-rolling'] }, { id: 'empty', code: 'EMPTY', steps: ['hot-rolling'] }],
    ingots: [{ id: 'm1', order_id: 'o1', order_code: 'ORDER-1', code: 'MATERIAL-1', completed_steps: 1, status: 'processing', process_route: [
      { sequence: 1, label: '第 1 道 · 热轧', status: '已完成', actual_completed: true, photo_count: 2, performed_at: '2026-11-01', output_weight: 90 },
      { sequence: 2, label: '第 2 道 · 热轧', status: '待审核', is_current_step: true, review_id: 7, photo_count: 1 },
    ] }],
  }
}

test('订单逐层展开固定工序和材料，重复工序不合并，刷新保留上下文', async () => {
  const { page } = pageHarness({ request: async () => treeWorkspace() })
  await page.fetchQueue(1)
  assert.equal(page.data.items[0].id, 'o1')
  assert.equal(page.data.items[0].steps.length, 0)
  page.toggleOrder({ currentTarget: { dataset: { id: 'o1' } } })
  assert.equal(page.data.items[0].steps.length, 2)
  assert.equal(page.data.items[0].steps[0].materials.length, 0)
  page.toggleStep({ currentTarget: { dataset: { id: 'o1:2' } } })
  assert.equal(page.data.items[0].steps[1].materials[0].status, '待审核')
  assert.equal(page.data.items[0].steps[0].materials.length, 0)
  page.openMaterial({ currentTarget: { dataset: { id: 'm1', sequence: 2 } } })
  assert.equal(page.data.selectedSequence, 2)
  await page.refresh()
  page.backMaterials()
  assert.equal(page.data.items[0].steps[1].expanded, true)
  page.toggleOrder({ currentTarget: { dataset: { id: 'empty' } } })
  page.toggleStep({ currentTarget: { dataset: { id: 'empty:1' } } })
  assert.equal(page.data.items[1].steps[0].count, 0)
})

test('首页扫码通过已登录管理接口定位材料，自动展开所属订单和当前工序', async () => {
  const calls = []
  const { page, wx } = pageHarness({ request: async (url, options) => {
    calls.push({ url, options })
    return url.endsWith('material-scan/') ? { ingot_id: 'm1', order_id: 'o1' } : treeWorkspace()
  } })
  page.data.user = { role: 'admin' }
  page.scanMaterial()
  wx.scan.success({ result: 'https://upload.example.test/?token=' + 'a'.repeat(43) }); wx.scan.complete()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls[0].url, '/outsourcing/material-scan/')
  assert.equal(calls[0].options.method, 'POST')
  assert.equal(calls[0].options.data.token, 'a'.repeat(43))
  assert.equal(page.data.material.id, 'm1')
  assert.equal(page.data.selectedSequence, 2)
  assert.equal(page.data.items[0].expanded, true)
  assert.equal(page.data.items[0].steps[1].expanded, true)
  page.backMaterials()
  assert.equal(page.data.material, null)
})

test('扫码取消和无效码不查询；陌生码或会话过期保留正确提示', async () => {
  let calls = 0
  const { page, wx } = pageHarness({ request: async () => { calls++; throw Object.assign(new Error('请重新登录'), { statusCode: 401 }) } })
  page.scanMaterial(); assert.equal(wx.scan, undefined)
  page.data.user = { role: 'admin' }
  page.scanMaterial(); wx.scan.fail({ errMsg: 'scanCode:fail cancel' }); wx.scan.complete()
  assert.equal(page.data.error, '')
  page.scanMaterial(); wx.scan.success({ result: 'not-a-material' }); wx.scan.complete()
  assert.match(page.data.error, /材料二维码/)
  assert.equal(calls, 0)
  page.scanMaterial(); wx.scan.success({ result: 'guoxin-photo:' + 'a'.repeat(43) }); wx.scan.complete()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls, 2) // 会话过期后重新获取登录验证码。
  assert.equal(page.data.user, null)
  assert.equal(page.data.items.length, 0)
  assert.match(page.data.error, /重新登录/)
})

test('扫码可定位未在当前分页的完工材料，返回时对应订单已展开', async () => {
  const workspace = treeWorkspace()
  workspace.orders = Array.from({ length: 21 }, (_, index) => ({ id: 'o' + index, code: String(index).padStart(2, '0'), steps: ['hot-rolling', 'hot-rolling'] }))
  Object.assign(workspace.ingots[0], { order_id: 'o20', completed_steps: 2, status: 'completed' })
  workspace.ingots[0].process_route.forEach(step => Object.assign(step, { status: '已完成', is_current_step: false, actual_completed: true }))
  const { page, wx } = pageHarness({ request: async url => url.endsWith('material-scan/') ? { ingot_id: 'm1' } : workspace })
  await page.fetchQueue(1)
  assert.equal(page.data.hasMore, true)
  page.data.user = { role: 'admin' }
  page.scanMaterial(); wx.scan.success({ result: 'a'.repeat(43) }); wx.scan.complete()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.data.page, 2)
  assert.equal(page.data.selectedSequence, 2)
  assert.equal(page.data.material.completed, true)
  page.backMaterials()
  assert.equal(page.data.items[0].id, 'o20')
  assert.equal(page.data.items[0].steps[1].expanded, true)
  assert.equal(wx.scrollTop, 0)
})
