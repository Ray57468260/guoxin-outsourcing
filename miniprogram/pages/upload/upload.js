const { request, uploadPhoto } = require('../../utils/api')

function statusText(capture) {
  if (capture.archived_at) return '已归档'
  if (capture.recognition_status === 'rejected') return '需重拍'
  if (capture.recognition_status === 'failed') return '识别失败'
  return '待识别'
}

function withStatus(capture) {
  return Object.assign({}, capture, { statusText: statusText(capture) })
}

Page({
  data: {
    ingotId: '',
    processes: [],
    processIndex: 0,
    processPass: 1,
    binding: null,
    bindBusy: false,
    photos: [],
    uploadBusy: false,
    results: [],
    recognizeBusyId: '',
  },

  onLoad(options) {
    this.setData({ ingotId: decodeURIComponent(options.ingot_id || '') })
    request('/outsourcing/workspace/').then(data => {
      const material = data.ingots.find(item => item.id === this.data.ingotId)
      if (!material) throw new Error('材料不存在，请重新扫码')
      const counts = {}
      const processes = material.steps.map(process => {
        counts[process] = (counts[process] || 0) + 1
        return { key: process, number: counts[process], label: data.processes[process] + ' · 第' + counts[process] + '次' }
      })
      this.setData({ processes })
    }).catch(error => wx.showToast({ title: error.message, icon: 'none' }))
  },

  onProcessChange(e) {
    this.setData({ processIndex: Number(e.detail.value), binding: null, photos: [], results: [] })
  },

  bindMaterial() {
    if (this.data.bindBusy) return
    this.setData({ bindBusy: true })
    const selected = this.data.processes[this.data.processIndex]
    if (!selected) {
      this.setData({ bindBusy: false })
      return
    }
    const process = selected.key
    request('/outsourcing/mock-scan/', {
      method: 'POST',
      data: { ingot_id: this.data.ingotId, process, process_pass: selected.number },
    })
      .then((data) => {
        this.setData({ binding: data, photos: [], results: [] })
        wx.showToast({ title: '绑定成功', icon: 'success' })
      })
      .catch((err) => wx.showToast({ title: err.message, icon: 'none' }))
      .finally(() => this.setData({ bindBusy: false }))
  },

  choosePhotos() {
    const remain = 8 - this.data.photos.length
    if (remain <= 0) {
      wx.showToast({ title: '最多 8 张', icon: 'none' })
      return
    }
    wx.chooseMedia({
      count: remain,
      mediaType: ['image'],
      sourceType: ['camera', 'album'],
      success: (res) => {
        const oversized = res.tempFiles.filter((f) => f.size > 10 * 1024 * 1024)
        const ok = res.tempFiles.filter((f) => f.size <= 10 * 1024 * 1024)
        if (oversized.length) {
          wx.showToast({ title: '有图片超过 10MB，已跳过', icon: 'none' })
        }
        this.setData({ photos: this.data.photos.concat(ok.map((f) => f.tempFilePath)) })
      },
    })
  },

  removePhoto(e) {
    const index = e.currentTarget.dataset.index
    const photos = this.data.photos.slice()
    photos.splice(index, 1)
    this.setData({ photos })
  },

  uploadAll() {
    if (this.data.uploadBusy || !this.data.binding || !this.data.photos.length) return
    const factory = this.data.binding.factory
    if (!factory) {
      wx.showToast({ title: '请先在订单工序填写加工厂', icon: 'none' })
      return
    }
    this.setData({ uploadBusy: true, results: [] })
    const token = this.data.binding.token
    const photos = this.data.photos
    const results = []
    // wx.uploadFile 一次只能传一个文件，逐张上传，每张生成一条采集记录。
    const chain = photos.reduce(
      (prev, filePath) =>
        prev.then(() =>
          uploadPhoto('/outsourcing/screenshots/', filePath, { scan_token: token, factory })
            .then((data) => results.push({ ok: true, capture: withStatus(data) }))
            .catch((err) => results.push({ ok: false, error: err.message }))
        ),
      Promise.resolve()
    )
    chain
      .then(() => {
        this.setData({ results, photos: [] })
        const okCount = results.filter((r) => r.ok).length
        wx.showToast({ title: '成功 ' + okCount + '/' + results.length, icon: 'none' })
      })
      .finally(() => this.setData({ uploadBusy: false }))
  },

  recognize(e) {
    const id = e.currentTarget.dataset.id
    if (this.data.recognizeBusyId) return
    this.setData({ recognizeBusyId: id })
    request('/outsourcing/screenshots/' + id + '/recognize/', {
      method: 'POST',
      data: { scan_token: this.data.binding.token },
      timeout: 150000,
    })
      .then((capture) => {
        const results = this.data.results.map((r) =>
          r.ok && r.capture.id === id ? { ok: true, capture: withStatus(capture) } : r
        )
        this.setData({ results })
        wx.showToast({ title: '识别完成', icon: 'success' })
      })
      .catch((err) => wx.showToast({ title: err.message, icon: 'none', duration: 3000 }))
      .finally(() => this.setData({ recognizeBusyId: '' }))
  },
})
