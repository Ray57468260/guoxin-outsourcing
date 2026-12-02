import { test } from 'node:test'
import assert from 'node:assert/strict'
import { matchesDateRange, processingDateLabel } from '../src/features/outsourcing/utils/outsourcingDates.js'

test('按真实发生日期筛选，包含边界，不把中间未加工日期算作命中', () => {
  const row = { processing_dates: ['2026-09-21', '2026-10-16'], due_date: '2026-11-01' }
  assert.equal(matchesDateRange(row, 'processing', ['2026-09-21', '2026-09-21']), true)
  assert.equal(matchesDateRange(row, 'processing', ['2026-10-16', '2026-10-16']), true)
  assert.equal(matchesDateRange(row, 'processing', ['2026-10-01', '2026-10-02']), false)
  assert.equal(matchesDateRange(row, 'due_date', ['2026-11-01', '2026-11-01']), true)
  assert.equal(matchesDateRange(row, 'processing', null), true)
  assert.equal(matchesDateRange({}, 'processing', ['2026-09-21', '2026-10-16']), false)
  assert.equal(matchesDateRange({}, 'due_date', ['2026-09-21', '2026-10-16']), false)
})

test('未记录日期不代填，单日不重复展示', () => {
  assert.equal(processingDateLabel({}), '未记录')
  assert.equal(processingDateLabel({ processing_started_on: '2026-09-21', last_processed_on: '2026-09-21' }), '2026-09-21')
  assert.equal(processingDateLabel({ processing_started_on: '2026-09-21', last_processed_on: '2026-10-16' }), '2026-09-21 至 2026-10-16')
})
