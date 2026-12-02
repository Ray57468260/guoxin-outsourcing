const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { prepareProcess, processPayload, processMultipart } = require('../utils/processForm')

function detail(completed = true) {
  return { revision: 'original', factory: '热轧厂', actual_completed: completed,
    expected_input_weight: '100', record: completed ? { input_weight: '100', output_weight: '90', performed_at: '2026-10-01T00:00:00+08:00', note: '' } : null,
    values: { hold_temperature_c: '1100', section_shape: 'round' }, field_labels: { hold_temperature_c: '温度', section_shape: '截面' },
    photos: [{ id: 'capture:watermark', url: '/api/outsourcing/example', removed: false }],
  }
}
function harness(api) {
  let page
  const wx = { showModal(options) { wx.modal = options }, showToast() {}, navigateBack() { wx.returned = true },
    chooseMedia(options) { wx.choose = options } }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/process-edit/process-edit.js'), 'utf8'), {
    Page(value) { page = value }, wx, require: name => name.includes('processForm') ? require('../utils/processForm') : api,
  })
  page.data = JSON.parse(JSON.stringify(page.data))
  page.setData = updates => Object.entries(updates).forEach(([key, value]) => {
    const keys = key.replace(/\[(\d+)\]/g, '.$1').split('.')
    const last = keys.pop()
    let target = page.data
    keys.forEach(key => { target = target[key] })
    target[last] = value
  })
  page.url = '/outsourcing/ingots/test/processes/1/'
  return { page, wx }
}

test('历史工序可编辑保存，沿用版本与移除照片清单，日期不含时间', async () => {
  let sent
  const { page, wx } = harness({ saveProcess: async (url, payload, photos) => { sent = { url, payload, photos }; return detail() } })
  page.setData(prepareProcess(detail()))
  page.input({ currentTarget: { dataset: { key: 'output_weight' } }, detail: { value: '95' } })
  page.fieldInput({ currentTarget: { dataset: { index: 0 } }, detail: { value: '1150' } })
  page.togglePhoto({ currentTarget: { dataset: { index: 0 } } })
  assert.equal(page.factoryChange, undefined)
  page.actualChange({ detail: { value: [] } })
  assert.equal(page.data.form.actual_completed, true)
  assert.equal(page.data.fields[0].original, '1100')
  assert.equal(page.data.loss, '5.000')
  page.save()
  assert.match(wx.modal.content, /进度保持不变/)
  wx.modal.success({ confirm: true })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(sent.payload.revision, 'original')
  assert.equal(sent.payload.output_weight, '95')
  assert.equal(sent.payload.factory, '热轧厂')
  assert.equal(sent.payload.values.hold_temperature_c, '1150')
  assert.equal(sent.payload.performed_at, '2026-10-01')
  assert.deepEqual(Array.from(sent.payload.removed_photo_ids), ['capture:watermark'])
  assert.equal(wx.returned, true)
})

test('补录完工需日期和产出，取消确认不保存，普通保存不推进', async () => {
  let requests = 0
  const { page, wx } = harness({ saveProcess: async () => { requests++; return detail(false) } })
  page.setData(prepareProcess(detail(false)))
  assert.equal(page.data.form.input_weight, '100')
  page.save()
  assert.match(wx.modal.content, /保存本次加工照片/)
  assert.equal(processPayload(page.data).actual_completed, false)
  wx.modal.success({ confirm: false })
  assert.equal(requests, 0)
  page.actualChange({ detail: { value: ['actual'] } })
  page.save()
  assert.match(page.data.error, /实际加工日期/)
  page.input({ currentTarget: { dataset: { key: 'performed_at' } }, detail: { value: '2026-10-02' } })
  page.input({ currentTarget: { dataset: { key: 'output_weight' } }, detail: { value: '80' } })
  page.save()
  assert.match(wx.modal.content, /完成本次加工/)
})

test('编辑页拒绝非管理员，保存冲突保留修改与补图供核对', async () => {
  const { page, wx } = harness({ request: async () => ({ user: { role: 'operator' } }), saveProcess: async () => { throw new Error('工序记录已更新，请重新打开编辑') } })
  await page.load()
  assert.match(page.data.error, /仅管理员/)
  assert.equal(page.data.detail, null)
  page.setData(prepareProcess(detail()))
  page.data.additions = [{ path: '/tmp/new.png', size: 8 }]
  page.input({ currentTarget: { dataset: { key: 'note' } }, detail: { value: '待保存' } })
  page.save(); wx.modal.success({ confirm: true })
  await new Promise(resolve => setImmediate(resolve))
  assert.match(page.data.error, /重新打开/)
  assert.equal(page.data.form.note, '待保存')
  assert.equal(page.data.additions.length, 1)
  assert.equal(wx.returned, undefined)
})

test('照片可移除再恢复，补图超限拒绝且不发送请求', () => {
  const { page, wx } = harness({})
  page.setData(prepareProcess(detail()))
  page.togglePhoto({ currentTarget: { dataset: { index: 0 } } })
  page.togglePhoto({ currentTarget: { dataset: { index: 0 } } })
  assert.equal(processPayload(page.data).removed_photo_ids.length, 0)
  page.choosePhotos()
  wx.choose.success({ tempFiles: [{ tempFilePath: '/tmp/huge', size: 11 * 1024 * 1024 }] })
  assert.equal(page.data.additions.length, 0)
  assert.match(page.data.error, /10MB/)
})

test('多张照片使用同一multipart请求，UTF8中文与二进制原图完整保留', async () => {
  const png = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 0, 128, 255]).buffer
  const jpeg = new Uint8Array([255, 216, 255, 0, 10, 255]).buffer
  const payload = { note: '人工核实：热轧🌡️', revision: 'v1', removed_photo_ids: ['capture:watermark'] }
  const body = processMultipart(payload, [png, jpeg])
  const form = await new Response(body.data, { headers: { 'Content-Type': body.contentType } }).formData()
  assert.deepEqual(JSON.parse(form.get('payload')), payload)
  const photos = form.getAll('photos')
  assert.equal(photos.length, 2)
  assert.deepEqual(new Uint8Array(await photos[0].arrayBuffer()), new Uint8Array(png))
  assert.deepEqual(new Uint8Array(await photos[1].arrayBuffer()), new Uint8Array(jpeg))
  assert.throws(() => processMultipart(payload, [new Uint8Array([1, 2, 3]).buffer]), /仅支持/)
  assert.throws(() => processMultipart(payload, Array(9).fill(png)), /最多补充8张/)
})

test('管理端补图保存携带登录Cookie和CSRF，所有照片在一次请求中提交', async () => {
  const calls = []
  const png = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]).buffer
  const wx = { request(options) { calls.push(options) }, getFileSystemManager: () => ({ readFile(options) { options.success({ data: png }) } }) }
  const context = { module: { exports: {} }, wx, require: name => name.includes('processForm') ? require('../utils/processForm') : { serverBase: () => 'http://127.0.0.1:8000' } }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../utils/adminApi.js'), 'utf8'), context)
  const api = context.module.exports
  let request = api.request('/auth/session/')
  calls[0].success({ statusCode: 200, cookies: ['sessionid=editor-test; HttpOnly'], data: { csrf_token: 'editor-csrf' } })
  await request
  request = api.saveProcess('/outsourcing/ingots/test/processes/1/', { note: '中文修改' }, [{ path: 'first.png' }, { path: 'second.png' }])
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls.length, 2)
  assert.equal(calls[1].method, 'POST')
  assert.equal(calls[1].header.Cookie, 'sessionid=editor-test')
  assert.equal(calls[1].header['X-CSRFToken'], 'editor-csrf')
  const form = await new Response(calls[1].data, { headers: { 'Content-Type': calls[1].header['Content-Type'] } }).formData()
  assert.equal(form.getAll('photos').length, 2)
  assert.equal(JSON.parse(form.get('payload')).note, '中文修改')
  calls[1].success({ statusCode: 200, data: { revision: 'saved' } })
  assert.equal((await request).revision, 'saved')
})
