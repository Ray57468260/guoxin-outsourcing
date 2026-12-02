const api = require('../../utils/adminApi')
const { chinaDate, reviewDate } = require('../../utils/reviewForm')

function requestId() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, char => {
    const value = Math.floor(Math.random() * 16)
    return (char === 'x' ? value : (value & 3) | 8).toString(16)
  })
}

Page({
  data: { busy: false, error: '', state: null, choices: [], target: 0, rows: [], weight: '', reason: '', maxDate: '', history: [] },
  onLoad(options) {
    if (!/^[0-9a-f-]{36}$/i.test(options.ingot || '')) { this.setData({ error: '材料信息无效。' }); return }
    this.url = '/outsourcing/ingots/' + options.ingot + '/progress/'
    this.load()
  },
  async run(action) {
    if (this.data.busy) return
    this.setData({ busy: true, error: '' })
    try { await action() } catch (error) { this.setData({ error: error.message }) }
    finally { this.setData({ busy: false }) }
  },
  load() { return this.run(async () => {
    const state = await api.request(this.url)
    this.pending = null
    this.setData({ state, choices: ['全部未开始', ...state.route.map(step => '已完成 ' + step.label)],
      target: state.completed_steps, weight: state.current_weight, rows: [], maxDate: chinaDate(),
      history: state.history.map(item => ({ ...item, date: reviewDate(item.time) })),
    })
  }) },
  targetChange(e) {
    if (this.data.busy || !this.data.state) return
    const target = Number(e.detail.value)
    const state = this.data.state
    if (!Number.isInteger(target) || target < 0 || target > state.route.length) return
    this.pending = null
    this.setData({ target, weight: target === 0 ? state.initial_weight : state.route[target - 1].output_weight ?? '',
      rows: state.route.slice(state.completed_steps, target).map(step => ({ sequence: step.sequence, label: step.label, performed_at: '', output_weight: '' })),
    })
  },
  input(e) {
    if (this.data.busy) return
    this.pending = null
    this.setData({ [e.currentTarget.dataset.key]: e.detail.value })
  },
  rowInput(e) {
    if (this.data.busy) return
    this.pending = null
    this.setData({ ['rows[' + e.currentTarget.dataset.index + '].' + e.currentTarget.dataset.key]: e.detail.value })
  },
  save() {
    if (this.data.busy || !this.data.state || this.data.target === this.data.state.completed_steps) return
    if (!this.data.reason.trim() || (this.data.target < this.data.state.completed_steps && String(this.data.weight).trim() === '')
      || this.data.rows.some(row => !row.performed_at || !String(row.output_weight).trim())) {
      this.setData({ error: '请填写调整原因，并补齐标红的日期和重量。' }); return
    }
    const backward = this.data.target < this.data.state.completed_steps
    wx.showModal({ title: '确认调整加工进度', content: backward
      ? '将已完成工序数从 ' + this.data.state.completed_steps + ' 回撤到 ' + this.data.target + '。原图和历史记录保留，回撤后的工序需重新核对报工，二维码将同步更新。'
      : '将按订单路线逐道补录实际加工，已完成工序数调整到 ' + this.data.target + '。确认日期和重量已经核实？',
      success: result => {
        if (!result.confirm) return
        this.run(async () => {
          if (!this.pending) this.pending = { request_id: requestId(), confirm: true, version: this.data.state.version,
            completed_steps: this.data.target, reason: this.data.reason.trim(), current_weight: this.data.weight,
            steps: this.data.rows.map(row => ({ sequence: row.sequence, performed_at: row.performed_at, output_weight: row.output_weight })),
          }
          await api.request(this.url, { method: 'POST', data: this.pending })
          wx.showToast({ title: '加工进度已更新', icon: 'success' })
          wx.navigateBack()
        })
      },
    })
  },
  back() { if (!this.data.busy) wx.navigateBack() },
})
