import { test } from 'node:test'
import assert from 'node:assert/strict'
import { actualQuantity, actualSpec, taskMaterialDetail } from '../src/features/outsourcing/utils/outsourcingTaskDetails.js'

test('重复工序按本道次数选取照片，隔离其他工序并去重已归档原页', () => {
  const item = {
    operations: [{ process: 'forging', sequence: 1 }, { process: 'forging', sequence: 3 }],
    steps: ['forging', 'annealing', 'forging'],
    records: [{ sequence: 3, source: 'document', photos: { original: '/original' } }],
    pending_photos: [
      { id: 'old', processing: { process: 'forging', process_pass: 1 }, photos: { a: '/old' } },
      { id: 'current', processing: { process: 'forging', process_pass: 2 }, photos: { a: '/original', b: '/new' } },
      { id: 'operation', operation: { sequence: 3 }, photos: { a: '/new', b: '/other' } },
      { id: 'wrong', processing: { process: 'annealing', process_pass: 2 }, photos: { a: '/wrong' } },
      { id: 'empty', operation: { sequence: 3 }, photos: {} },
    ],
  }
  const detail = taskMaterialDetail(item, { process: 'forging', sequence: 3 })
  assert.equal(detail.processPass, 2)
  assert.deepEqual(detail.captures.map(capture => capture.id), ['current', 'operation'])
  assert.deepEqual(detail.photos, [
    { url: '/original', label: '质量文件原页' },
    { url: '/new', label: '过程截图' },
    { url: '/other', label: '过程截图' },
  ])
  assert.equal(item.pending_photos.length, 5)
})

test('未关联生产工序的材料按工艺路线计算次数，无照片或履历时保留空值', () => {
  const detail = taskMaterialDetail({ operations: [], records: [], steps: ['hot-rolling', 'annealing', 'hot-rolling'] },
    { process: 'hot-rolling', sequence: 3 })
  assert.equal(detail.processPass, 2)
  assert.equal(detail.record, undefined)
  assert.deepEqual(detail.photos, [])
})

test('实测规格优先，要求值明确标注；实际数量零值不显示为未记录', () => {
  const detail = values => ({ record: { actual_values: values }, operation: { requirements: { output_spec: '30×40' } } })
  assert.equal(actualSpec(detail({ product_spec_mm: '29×39', diameter_mm: '30' })), '29×39')
  assert.equal(actualSpec(detail({ section_shape: 'round', diameter_mm: '30' })), 'Φ30')
  assert.equal(actualSpec(detail({ section_shape: 'rectangle', width_mm: '29', thickness_mm: '39' })), '29×39')
  assert.equal(actualSpec(detail({})), '30×40（要求）')
  assert.equal(actualSpec({}), '未配置')
  assert.equal(actualQuantity(detail({ quantity: 0 })), 0)
  assert.equal(actualQuantity(detail({ quantity: '' })), '未记录')
  assert.equal(actualQuantity({}), '未记录')
})
