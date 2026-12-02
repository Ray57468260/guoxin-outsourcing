import { test } from 'node:test'
import assert from 'node:assert/strict'
import { displayNumber, displayNumericText } from '../src/composables/useNumberVisibility.js'
import { formatMoney, productAmounts, sumProductAmounts } from '../src/utils.js'

test('业务数字直接显示，保留零值、负值、比例和文本中的金额', () => {
  for (const value of [0, 21000, -25.5, '94.05%']) assert.equal(displayNumber(value), value)
  assert.equal(formatMoney(0), '0.00')
  assert.equal(formatMoney(12345.67), '12,345.67')
  assert.equal(displayNumericText('投入 21,000 kg，损耗 4.94%'), '投入 21,000 kg，损耗 4.94%')
})

test('金额、重量及比例的展示不改动原数据', () => {
  const data = { amount: '12345.67', weight: '9879.942', rate: 94.05 }
  const original = structuredClone(data)
  assert.deepEqual([formatMoney(data.amount), displayNumber(data.weight), displayNumber(data.rate)], ['12,345.67', '9879.942', 94.05])
  assert.deepEqual(data, original)
})

test('数值展示不影响数量、价税计算或待保存数据', () => {
  const product = { quantity: '2', price: '100', tax_rate: '13%' }
  const original = structuredClone(product)
  assert.deepEqual(productAmounts(product), { preTax: 200, afterTax: 226 })
  assert.deepEqual(sumProductAmounts([product]), { pre: 200, after: 226, tax: 26 })
  assert.deepEqual(product, original)
})
