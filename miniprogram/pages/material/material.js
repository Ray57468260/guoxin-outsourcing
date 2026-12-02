const { serverBase, photoRequest } = require('../../utils/photoApi')
const { launchToken } = require('../../utils/photoEntry')
function submissionId() {
  // 仅标识网络重试，不承担认证；权限由固定材料码控制。
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, char => {
    const value = Math.floor(Math.random() * 16)
    return (char === 'x' ? value : (value & 3) | 8).toString(16)
  })
}
Page({
  data: { material: null, choices: [], choiceIndex: -1, selected: null, photos: [], loading: false, uploadBusy: false, canSubmit: false, error: '', results: [], blocked: false },
  onLoad(options) { this.token = launchToken(options); this.base = serverBase(); this.loadMaterial() },
  onShow() { if (getApp().globalData.pendingToken) this.consumeEntry(); else if (this.data.material) this.loadMaterial() },
  consumeEntry() {
    const app = getApp()
    const next = app.globalData.pendingToken
    if (!next || this.data.uploadBusy) return
    app.globalData.pendingToken = ''
    if (next === this.token) { this.loadMaterial(); return }
    const change = () => {
      this.token = next; this.base = serverBase()
      this.pendingSelectionKey = ''
      this.setData({ material: null, choices: [], selected: null, choiceIndex: -1, photos: [], results: [], error: '', blocked: false, loading: false })
      this.loadMaterial()
    }
    if (this.data.photos.length) wx.showModal({ title: '切换材料', content: '当前还有未提交的照片，切换后需重新选择，是否继续？', success: res => { if (res.confirm) change() } })
    else change()
  },
  async loadMaterial() {
    if (this.data.uploadBusy || this.data.loading) return
    const token = this.token
    const previousKey = this.pendingSelectionKey || (this.data.selected && this.data.selected.key)
    if (this.data.photos.length && previousKey) this.pendingSelectionKey = previousKey
    this.setData({ loading: true, error: '' })
    try {
      const material = await photoRequest(this.base, token)
      if (this.token !== token) return
      const choices = material.choices || []
      const index = previousKey && this.data.photos.length ? choices.findIndex(choice => choice.key === previousKey) : (choices.length ? 0 : -1)
      this.setData({ material, choices, choiceIndex: index, selected: choices[index] || null, blocked: false })
      if (index < 0 && this.data.photos.length) this.setData({ error: '当前工序已变化，请移除原工序的加工照片，再刷新并重新拍照。' })
    } catch (error) {
      if (this.token === token) this.setData({ error: error.message, blocked: [403, 404].includes(error.statusCode) })
    } finally { if (this.token === token) this.setData({ loading: false }) }
  },
  choosePhotos() {
    if (this.data.photos.some(photo => photo.uploadGroup)) { wx.showToast({ title: '请先完成本次失败照片重试', icon: 'none' }); return }
    if (this.data.uploadBusy || this.data.loading || this.data.blocked || !this.data.selected || !this.data.selected.available) return
    const remain = 8 - this.data.photos.length
    if (remain <= 0) return
    const token = this.token
    const key = this.data.selected.key
    wx.chooseMedia({ count: remain, mediaType: ['image'], sourceType: ['camera', 'album'], sizeType: ['compressed'], success: res => {
      if (token !== this.token || this.data.uploadBusy || this.data.loading || this.data.selected?.key !== key) return
      const valid = res.tempFiles.filter(file => file.size <= 10 * 1024 * 1024)
      const additions = valid.map(file => ({ path: file.tempFilePath, submissionId: submissionId(), error: '' }))
      this.updatePhotos(this.data.photos.concat(additions).slice(0, 8))
      if (valid.length !== res.tempFiles.length) wx.showToast({ title: '超过10MB的图片已跳过', icon: 'none' })
    }, fail: err => { if (!String(err.errMsg).includes('cancel')) wx.showToast({ title: '请检查相机或相册使用权限', icon: 'none' }) } })
  },
  updatePhotos(photos) {
    if (!photos.length) this.pendingSelectionKey = ''
    else if (this.data.selected) this.pendingSelectionKey = this.data.selected.key
    this.setData({ photos, canSubmit: photos.length > 0 })
  },
  removePhoto(e) {
    if (this.data.uploadBusy || this.data.loading) return
    if (this.data.photos.some(photo => photo.uploadGroup)) { wx.showToast({ title: '本次已提交，请重试完成整组', icon: 'none' }); return }
    const photos = this.data.photos.filter(photo => photo.submissionId !== e.currentTarget.dataset.id)
    this.updatePhotos(photos)
    if (!photos.length && this.data.choiceIndex < 0) this.loadMaterial()
  },
  previewPhoto(e) { wx.previewImage({ current: e.currentTarget.dataset.path, urls: this.data.photos.map(photo => photo.path) }) },
  async uploadAll() {
    if (this.data.uploadBusy || this.data.loading || this.data.blocked || !this.data.selected?.available || !this.data.photos.length) return
    const token = this.token
    const base = this.base
    const selection = Object.assign({}, this.data.selected)
    const groupId = this.data.photos[0].uploadGroup || submissionId()
    const pending = this.data.photos.map((photo, index) => photo.uploadGroup ? photo : {
      ...photo, uploadGroup: groupId, photoIndex: index + 1, photoCount: this.data.photos.length,
    })
    const failed = []
    const results = []
    this.setData({ uploadBusy: true, error: '' })
    try {
      // 同次提交共用分组，失败重试保持组号、照片序号和原总数，避免重复计量。
      for (const photo of pending) {
        try {
          try {
            await photoRequest(base, token, photo, selection)
          } catch (error) {
            if (error.statusCode !== 400 || !/工序选择已过期/.test(error.message)) throw error
            const current = await photoRequest(base, token)
            const choice = (current.choices || []).find(item => item.key === selection.key)
            if (!choice?.available || choice.factory !== selection.factory) {
              throw new Error('工序或加工厂已变化，请返回首页重新扫码确认。')
            }
            selection.ticket = choice.ticket
            await photoRequest(base, token, photo, selection)
          }
          results.push({ ok: true, label: '照片已保存' })
        } catch (error) {
          failed.push(Object.assign({}, photo, { error: error.message }))
          results.push({ ok: false, label: error.message })
          if (error.statusCode === 400 && /全部工序|当前工序已变化/.test(error.message)) {
            failed.push(...pending.slice(results.length))
            this.setData({ blocked: true, selected: null, error: error.message })
            if (/全部工序/.test(error.message)) this.setData({ 'material.completed': true, choices: [] })
            break
          }
          if ([403, 404].includes(error.statusCode)) {
            failed.push(...pending.slice(results.length))
            this.setData({ blocked: true, error: error.message })
            break
          }
        }
      }
      this.updatePhotos(failed)
      this.setData({ results })
      const saved = results.filter(item => item.ok).length
      if (!failed.length) {
        getApp().globalData.uploadSuccess = '已保存 ' + saved + ' 张照片，本次加工已上报，数量识别后由管理员核对。'
        wx.reLaunch({ url: '/pages/scan/scan' })
      } else {
        wx.showToast({ title: '已保存' + saved + '张，请查看失败原因', icon: 'none' })
      }
    } finally { this.setData({ uploadBusy: false }); if (this.data.photos.length) this.consumeEntry() }
  },
  goHome() { if (!this.data.uploadBusy) wx.reLaunch({ url: '/pages/scan/scan' }) },
})
