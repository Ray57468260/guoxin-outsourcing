const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { parseEntry, launchToken } = require('../utils/photoEntry')
const tokenA = 'A'.repeat(43)
const tokenB = 'B'.repeat(43)
const firstChoice = { key: 'forging:1', process: 'forging', process_pass: 1, available: true, ticket: 'first-ticket' }
const secondChoice = { key: 'forging:2', process: 'forging', process_pass: 2, available: true, ticket: 'second-ticket' }

function pageHarness(request) {
  let page
  const app = { globalData: { pendingToken: '' } }
  const wx = { reLaunch(options) { wx.lastLaunch = options.url }, showToast() {}, showModal(options) { options.success({ confirm: false }) } }
  const context = {
    require(name) {
      if (name.includes('photoApi')) return { serverBase: () => 'https://fixed.example.test', photoRequest: request }
      return { launchToken }
    },
    Page(config) { page = config }, wx, getApp: () => app, console,
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/material/material.js'), 'utf8'), context)
  page.data = JSON.parse(JSON.stringify(page.data))
  page.setData = updates => Object.assign(page.data, updates)
  return { page, app, wx }
}

test('选图不调用接口和AI，提交直接保存照片', async () => {
  const calls = []
  const { page, wx } = pageHarness(async (base, token, photo, selection, validating) => {
    calls.push({ path: photo.path, validating })
    return { received: true }
  })
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice })
  wx.chooseMedia = options => options.success({ tempFiles: [{ tempFilePath: '/valid', size: 20 }, { tempFilePath: '/other', size: 20 }] })
  page.choosePhotos()
  assert.equal(calls.length, 0)
  assert.equal(page.data.canSubmit, true)
  await page.uploadAll()
  assert.equal(calls.length, 2)
  assert.equal(calls[0].validating, undefined)
  assert.equal(page.data.photos.length, 0)
})

test('二维码与启动q只解码一次，拒绝旧材料码、重复token及嵌套编码', () => {
  assert.equal(parseEntry('guoxin-photo:' + tokenA), tokenA)
  assert.equal(parseEntry('https://entry.example.test/photo/?token=' + tokenA), tokenA)
  assert.equal(launchToken({ q: encodeURIComponent('https://entry.example.test/photo/?token=' + tokenA) }), tokenA)
  assert.equal(launchToken({ token: tokenA }), tokenA)
  assert.equal(launchToken({ q: encodeURIComponent(encodeURIComponent('https://entry.example.test/?token=' + tokenA)) }), '')
  assert.equal(launchToken({ q: '%ZZ' }), '')
  assert.equal(parseEntry('https://entry.example.test/?token=' + tokenA + '&token=' + tokenB), '')
  assert.equal(parseEntry('12345678-1234-1234-1234-123456789012'), '')
})

test('失败只保留失败照片，重试沿用submissionId', async () => {
  const calls = []
  let failSecond = true
  const { page, app, wx } = pageHarness(async (base, token, photo) => {
    calls.push({ base, token, id: photo.submissionId, group: photo.uploadGroup, index: photo.photoIndex, count: photo.photoCount })
    if (photo.submissionId === 'second' && failSecond) throw new Error('网络中断')
    return { received: true }
  })
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice, photos: [{ path: '/first', submissionId: 'first', validationStatus: 'passed' }, { path: '/second', submissionId: 'second', validationStatus: 'passed' }] })
  await page.uploadAll()
  assert.equal(page.data.photos.length, 1)
  assert.equal(page.data.photos[0].submissionId, 'second')
  assert.equal(wx.lastLaunch, undefined)
  failSecond = false
  page.updatePhotos(page.data.photos.map(photo => ({ ...photo, error: '', validationStatus: 'passed' })))
  await page.uploadAll()
  assert.equal(page.data.photos.length, 0)
  assert.equal(wx.lastLaunch, '/pages/scan/scan')
  assert.match(app.globalData.uploadSuccess, /已保存 1 张/)
  assert.deepEqual(calls.map(call => call.id), ['first', 'second', 'second'])
  assert.ok(calls[0].group)
  assert.equal(new Set(calls.map(call => call.group)).size, 1)
  assert.deepEqual(calls.map(call => call.index), [1, 2, 2])
  assert.deepEqual(calls.map(call => call.count), [2, 2, 2])
})

test('上传中热启动不会错绑到新材料或链接内服务器', async () => {
  let release
  const waiting = new Promise(resolve => { release = resolve })
  const calls = []
  const { page, app } = pageHarness(async (base, token, photo, selection) => {
    calls.push({ base, token, photo, selection })
    if (photo) await waiting
    return { material_code: '另一材料', choices: [firstChoice] }
  })
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice, photos: [{ path: '/one', submissionId: 'one', validationStatus: 'passed' }, { path: '/two', submissionId: 'two', validationStatus: 'passed' }] })
  const upload = page.uploadAll()
  app.globalData.pendingToken = tokenB
  page.consumeEntry()
  assert.equal(page.token, tokenA)
  release()
  await upload
  assert.equal(calls[0].token, tokenA)
  assert.equal(calls[1].token, tokenA)
  assert.equal(calls[1].selection.process_pass, 1)
  assert.equal(calls[0].base, 'https://fixed.example.test')
  assert.equal(app.globalData.pendingToken, tokenB)
  assert.match(app.globalData.uploadSuccess, /已保存 2 张/)
})

test('暂停或达到日限额时停止后续上传，未传照片均保留', async () => {
  let calls = 0
  const { page } = pageHarness(async () => {
    calls++
    const error = new Error('该材料今日提交已达80张')
    error.statusCode = 403
    throw error
  })
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice, photos: [{ path: '/one', submissionId: 'one', validationStatus: 'passed' }, { path: '/two', submissionId: 'two', validationStatus: 'passed' }] })
  await page.uploadAll()
  assert.equal(calls, 1)
  assert.equal(page.data.photos.length, 2)
  assert.equal(page.data.blocked, true)
})

test('材料冷启动获取信息，热启动未提交照片选择保留', async () => {
  const calls = []
  const { page, app } = pageHarness(async (base, token) => {
    calls.push({ base, token })
    return { material_code: '测试材料', choices: [firstChoice, secondChoice] }
  })
  page.onLoad({ q: encodeURIComponent('https://untrusted.example.test/?token=' + tokenA) })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls[0].base, 'https://fixed.example.test')
  assert.equal(page.data.material.material_code, '测试材料')
  page.setData({ photos: [{ path: '/unsaved', submissionId: 'one', validationStatus: 'passed' }] })
  app.globalData.pendingToken = tokenB
  page.consumeEntry()
  assert.equal(page.token, tokenA)
  assert.equal(page.data.photos.length, 1)
})

test('接口429提供中文提示且上传凭证仅放请求头', async () => {
  let captured
  const context = {
    module: { exports: {} }, require: () => ({ API_BASE_URL: 'https://fixed.example.test' }),
    wx: { uploadFile(options) { captured = options; options.success({ statusCode: 429, data: '{}' }) } },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../utils/photoApi.js'), 'utf8'), context)
  await assert.rejects(context.module.exports.photoRequest('https://fixed.example.test', tokenA, { path: '/one', submissionId: 'one', validationStatus: 'passed' }, firstChoice), /过于频繁/)
  assert.equal(captured.header['X-Upload-Token'], tokenA)
  assert.equal(captured.url.includes(tokenA), false)
  assert.equal(captured.formData.submission_id, 'one')
  assert.equal(captured.formData.process_pass, 1)
  assert.equal(captured.formData.factory_id, undefined)
})

test('有待传照片禁止切工序；工序被移除后不自动改绑照片', async () => {
  const { page } = pageHarness(async () => ({ material_code: '测试材料', choices: [secondChoice] }))
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, choices: [firstChoice, secondChoice], selected: firstChoice, photos: [{ path: '/one', submissionId: 'one', validationStatus: 'passed' }] })
  assert.equal(page.data.selected.key, firstChoice.key)
  await page.loadMaterial()
  assert.equal(page.data.selected, null)
  assert.match(page.data.error, /当前工序已变化/)
  await page.loadMaterial()
  assert.equal(page.data.selected, null)
  page.removePhoto({ currentTarget: { dataset: { id: 'one' } } })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.data.selected.key, secondChoice.key)
})

test('刷新当前工序取新工厂票据，保留失败照片编号', async () => {
  const updated = Object.assign({}, firstChoice, { factory: '当前工厂', ticket: 'new-ticket' })
  const { page } = pageHarness(async () => ({ material_code: '测试材料', choices: [updated] }))
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice, photos: [{ path: '/failed', submissionId: 'stable-id', validationStatus: 'passed' }] })
  await page.loadMaterial()
  assert.equal(page.data.selected.ticket, 'new-ticket')
  assert.equal(page.data.photos[0].submissionId, 'stable-id')
})

test('扫码自动进入后端当前工序，无需选择', async () => {
  let chooseCalls = 0
  const { page, wx } = pageHarness(async () => ({ material_code: '测试材料', choices: [secondChoice] }))
  wx.chooseMedia = () => { chooseCalls++ }
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  await page.loadMaterial()
  assert.equal(page.data.selected.key, secondChoice.key)
  assert.equal(page.onChoiceChange, undefined)
  page.choosePhotos()
  assert.equal(chooseCalls, 1)
})

test('刷新中不能改工序、选照片、上传或并发刷新', async () => {
  let release
  let calls = 0
  let chooseCalls = 0
  const waiting = new Promise(resolve => { release = resolve })
  const { page, wx } = pageHarness(async () => { calls++; await waiting; return { choices: [firstChoice, secondChoice] } })
  wx.chooseMedia = () => { chooseCalls++ }
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ material: {}, selected: firstChoice, choices: [firstChoice, secondChoice], photos: [{ path: '/one', submissionId: 'one', validationStatus: 'passed' }] })
  const loading = page.loadMaterial()
  page.choosePhotos()
  await page.uploadAll()
  await page.loadMaterial()
  assert.equal(calls, 1)
  assert.equal(chooseCalls, 0)
  assert.equal(page.data.selected.key, firstChoice.key)
  release()
  await loading
  assert.equal(page.data.selected.key, firstChoice.key)
  assert.equal(page.data.photos[0].submissionId, 'one')
})

async function simulateTransportFailure(failure, uploading = true) {
  const context = {
    module: { exports: {} }, require: () => ({ API_BASE_URL: 'https://fixed.example.test' }),
    console: { log() { throw new Error('诊断不能写入console') }, error() { throw new Error('诊断不能写入console') } },
    wx: { uploadFile(options) { options.fail(failure) }, request(options) { options.fail(failure) } },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../utils/photoApi.js'), 'utf8'), context)
  try {
    await context.module.exports.photoRequest('https://fixed.example.test', tokenA, uploading ? { path: '/one', submissionId: 'one', validationStatus: 'passed' } : null, firstChoice)
    assert.fail('应返回连接诊断')
  } catch (error) { return error }
}

test('上传合法域名失败提供安全中文类别，原始详情仅留内存', async () => {
  const raw = 'uploadFile:fail url not in domain list https://private.example.test/?token=' + tokenA
  const error = await simulateTransportFailure({ errMsg: raw, errCode: 600001 })
  assert.equal(error.category, 'domain')
  assert.match(error.message, /上传域名.*uploadFile合法域名/)
  assert.match(error.message, /错误码：600001/)
  assert.match(error.message, /照片已保留/)
  assert.equal(error.rawErrMsg, raw)
  assert.equal(error.message.includes(tokenA), false)
  assert.equal(error.message.includes('private.example.test'), false)
  assert.equal(JSON.stringify(error).includes('private.example.test'), false)
})

test('请求合法域名失败区分request配置', async () => {
  const error = await simulateTransportFailure({ errMsg: 'request:fail url not in domain list' }, false)
  assert.equal(error.category, 'domain')
  assert.match(error.message, /request合法域名/)
  assert.equal(error.message.includes('照片已保留'), false)
})

test('TLS证书与握手失败不误报普通网络', async () => {
  for (const errMsg of ['uploadFile:fail ssl hand shake error', 'request:fail certificate verify failed', 'request:fail TLS handshake failed', 'uploadFile:fail ERR_SSL_PROTOCOL_ERROR', 'request:fail ERR_TLS_CERT_ALTNAME_INVALID']) {
    const error = await simulateTransportFailure({ errMsg })
    assert.equal(error.category, 'tls')
    assert.match(error.message, /TLS证书或握手失败/)
  }
})

test('超时与临时文件不存在分别显示可操作诊断', async () => {
  const timeout = await simulateTransportFailure({ errMsg: 'uploadFile:fail timeout', errCode: '-1' })
  assert.equal(timeout.category, 'timeout')
  assert.match(timeout.message, /连接超时/)
  assert.equal(timeout.errCode, -1)
  for (const errMsg of ['uploadFile:fail file not exist', 'uploadFile:fail no such file wxfile://tmp/private.png']) {
    const missing = await simulateTransportFailure({ errMsg })
    assert.equal(missing.category, 'file')
    assert.match(missing.message, /重新拍摄或选择/)
    assert.match(missing.message, /失败记录已保留/)
    assert.equal(missing.message.includes('照片已保留'), false)
  }
})

test('未知网络失败不猜根因，不展示非数字错误码或URL中的诊断词', async () => {
  const error = await simulateTransportFailure({
    errMsg: 'uploadFile:fail connection failed https://tls.example.test/timeout?token=' + tokenA,
    errCode: 'https://private.example.test/?token=' + tokenA,
  })
  assert.equal(error.category, 'network')
  assert.match(error.message, /网络连接/)
  assert.equal(error.errCode, undefined)
  assert.equal(error.message.includes('https://'), false)
  assert.equal(error.message.includes(tokenA), false)
})


test('票据过期自动更新同工序票据并重试，不增加刷新按钮', async () => {
  const calls = []
  const { page, wx } = pageHarness(async (base, token, photo, choice) => {
    if (!photo) return { choices: [{ ...firstChoice, ticket: 'renewed' }] }
    calls.push({ id: photo.submissionId, ticket: choice.ticket })
    if (choice.ticket !== 'renewed') {
      const error = new Error('工序选择已过期，请刷新工序信息后重试')
      error.statusCode = 400
      throw error
    }
    return { received: true }
  })
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ selected: firstChoice, photos: [{ path: '/one', submissionId: 'stable', validationStatus: 'passed' }] })
  await page.uploadAll()
  assert.deepEqual(calls.map(item => item.id), ['stable', 'stable'])
  assert.equal(calls[1].ticket, 'renewed')
  assert.equal(wx.lastLaunch, '/pages/scan/scan')
})


test('未分派和全部完工时不可拍照上传', async () => {
  let chooseCalls = 0
  const { page, wx } = pageHarness(async () => ({ completed: true, choices: [] }))
  wx.chooseMedia = () => { chooseCalls++ }
  page.setData({ selected: { ...firstChoice, available: false } })
  page.choosePhotos()
  assert.equal(chooseCalls, 0)
  await page.loadMaterial()
  assert.equal(page.data.selected, null)
  page.choosePhotos()
  assert.equal(chooseCalls, 0)
})

test('再次扫描同一码刷新当前工序，自动进入下一道', async () => {
  const { page, app } = pageHarness(async () => ({ choices: [secondChoice] }))
  page.token = tokenA
  page.base = 'https://fixed.example.test'
  page.setData({ selected: firstChoice })
  app.globalData.pendingToken = tokenA
  page.consumeEntry()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.data.selected.key, secondChoice.key)
})
