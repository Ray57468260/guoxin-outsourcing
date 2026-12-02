import test from 'node:test'
import assert from 'node:assert/strict'
import { createChunkRecovery, isChunkLoadError } from '../src/router/chunkRecovery.js'

const chunkError = new TypeError('Failed to fetch dynamically imported module: http://localhost/static/assets/UsersView-old.js')

function environment() {
  const entries = new Map()
  const redirects = []
  let time = 1_000
  const options = {
    getStorage: () => ({
      getItem: key => entries.get(key) ?? null,
      setItem: (key, value) => entries.set(key, value),
      removeItem: key => entries.delete(key),
    }),
    reload: href => redirects.push(href),
    now: () => time,
  }
  return { entries, redirects, options, advance: value => { time += value } }
}

test('旧版懒加载脚本和样式失效时可识别，普通业务错误不触发刷新', () => {
  for (const message of [
    chunkError.message,
    'Importing a module script failed.',
    'error loading dynamically imported module: /static/assets/UsersView-old.js',
    'Unable to preload CSS for /static/assets/UsersView-old.css',
    'Loading chunk 12 failed.',
  ]) assert.equal(isChunkLoadError(new Error(message)), true)
  const env = environment()
  assert.equal(createChunkRecovery(env.options).recover(new Error('Request failed with status code 404'), '/users', '#/users'), false)
  assert.deepEqual(env.redirects, [])
  assert.equal(env.entries.size, 0)
})

test('资源失效时刷新一次并保留原本要进入的页面和查询参数', () => {
  const env = environment()
  const recovery = createChunkRecovery(env.options)
  assert.equal(recovery.recover(chunkError, '/users?search=abc', '#/users?search=abc'), true)
  assert.deepEqual(env.redirects, ['#/users?search=abc'])
  assert.equal(recovery.recover(chunkError, '/users?search=abc', '#/users?search=abc'), false)
})

test('刷新后资源仍失效不反复刷新，跨路由失败也受到限制', () => {
  const env = environment()
  createChunkRecovery(env.options).recover(chunkError, '/users', '#/users')
  const nextPage = createChunkRecovery(env.options)
  assert.equal(nextPage.recover(chunkError, '/users', '#/users'), false)
  assert.equal(nextPage.recover(chunkError, '/login', '#/login'), false)
  assert.deepEqual(env.redirects, ['#/users'])
  env.advance(60_000)
  assert.equal(nextPage.recover(chunkError, '/users', '#/users'), true)
})

test('目标页面成功打开后解除重试限制，其他页面成功不误清除', () => {
  const env = environment()
  createChunkRecovery(env.options).recover(chunkError, '/users', '#/users')
  const nextPage = createChunkRecovery(env.options)
  nextPage.loaded('/dashboard')
  assert.equal(nextPage.recover(chunkError, '/users', '#/users'), false)
  nextPage.loaded('/users')
  assert.equal(env.entries.size, 0)
  assert.equal(nextPage.recover(chunkError, '/account', '#/account'), true)
})

test('浏览器禁用存储时不自动刷新，保留错误提示的处理路径', () => {
  const env = environment()
  const recovery = createChunkRecovery({
    ...env.options,
    getStorage: () => { throw new Error('Storage blocked') },
  })
  assert.equal(recovery.recover(chunkError, '/users', '#/users'), false)
  assert.doesNotThrow(() => recovery.loaded('/users'))
  assert.deepEqual(env.redirects, [])
})
