import { test } from 'node:test'
import assert from 'node:assert/strict'
import { plannedPhotoGroups } from '../src/features/outsourcing/utils/outsourcingProcesses.js'

test('工艺入口只取订单路线，不受质量附件和照片数量影响', () => {
  const material = { steps: ['hot-rolling', 'hot-rolling', 'peeling', 'cold-drawing'] }
  const groups = plannedPhotoGroups(material)
  assert.deepEqual(groups.map(item => [item.key, item.passes.map(pass => pass.sequence)]), [
    ['hot-rolling', [1, 2]], ['peeling', [3]], ['cold-drawing', [4]],
  ])
  assert.deepEqual(plannedPhotoGroups({ ...material, quality_document: {}, pending_photos: Array(10).fill({}) }), groups)
  assert.deepEqual(groups[0].passes.map(item => item.number), [1, 2])
})

test('工艺路线为空时不制造默认工序', () => {
  assert.deepEqual(plannedPhotoGroups(null), [])
  assert.deepEqual(plannedPhotoGroups({ steps: [] }), [])
})
