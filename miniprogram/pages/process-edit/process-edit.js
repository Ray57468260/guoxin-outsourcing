const api = require('../../utils/adminApi')
const { prepareProcess, processPayload, processLoss } = require('../../utils/processForm')

Page({
  data: { busy: false, error: '', detail: null, form: {}, fields: [],
    photos: [], additions: [], shapes: ['未记录', '圆形', '矩形'], maxDate: '' },
  onLoad(options) {
    if (!/^[0-9a-f-]{36}$/i.test(options.ingot || '') || !/^[1-9]\d*$/.test(options.sequence || '')) {
      this.setData({ error: '加工信息无效，请返回材料重新打开。' }); return
    }
    this.url = '/outsourcing/ingots/' + options.ingot + '/processes/' + options.sequence + '/'
    this.load()
  },
  onUnload() { this.closed = true },
  async run(action) {
    if (this.data.busy) return
    this.setData({ busy: true, error: '' })
    try { await action() } catch (error) { if (!this.closed) this.setData({ error: error.message }) }
    finally { if (!this.closed) this.setData({ busy: false }) }
  },
  load() { return this.run(async () => {
    const session = await api.request('/auth/session/')
    if (session.user?.role !== 'admin') throw new Error('此功能仅管理员可用，请返回管理端登录。')
    if (session.user.must_change_password) throw new Error('请返回管理端修改初始密码。')
    this.setData(prepareProcess(await api.request(this.url)))
    for (let index = 0; index < this.data.photos.length; index++) {
      try {
        const path = await api.photo(this.data.photos[index].url)
        if (!this.closed) this.setData({ ['photos[' + index + '].path']: path })
      } catch (_) {
        if (!this.closed) this.setData({ ['photos[' + index + '].error']: '原图加载失败，请返回后重新打开。' })
      }
    }
  }) },
  input(e) {
    if (this.data.busy) return
    this.setData({ ['form.' + e.currentTarget.dataset.key]: e.detail.value })
    this.setData({ loss: processLoss(this.data.form.input_weight, this.data.form.output_weight) })
  },
  fieldInput(e) { if (!this.data.busy) this.setData({ ['fields[' + e.currentTarget.dataset.index + '].value']: e.detail.value }) },
  shapeChange(e) {
    if (this.data.busy) return
    const index = e.currentTarget.dataset.index
    const value = Number(e.detail.value)
    this.setData({ ['fields[' + index + '].value']: ['', 'round', 'rectangle'][value], ['fields[' + index + '].shapeIndex']: value })
  },
  actualChange(e) {
    if (!this.data.busy && !this.data.detail.actual_completed) this.setData({ 'form.actual_completed': e.detail.value.includes('actual') })
  },
  togglePhoto(e) {
    if (this.data.busy) return
    const index = e.currentTarget.dataset.index
    this.setData({ ['photos[' + index + '].removed']: !this.data.photos[index].removed })
  },
  choosePhotos() {
    if (this.data.busy || this.data.additions.length >= 8) return
    wx.chooseMedia({ count: 8 - this.data.additions.length, mediaType: ['image'], sourceType: ['camera', 'album'], sizeType: ['compressed'],
      success: result => {
        if (this.closed || this.data.busy) return
        const additions = this.data.additions.concat(result.tempFiles.map(file => ({ path: file.tempFilePath, size: file.size })))
        if (additions.length > 8 || additions.some(file => file.size > 10 * 1024 * 1024) || additions.reduce((n, file) => n + file.size, 0) > 30 * 1024 * 1024) {
          this.setData({ error: '每次最多补充8张图片，单张10MB，总计30MB。' }); return
        }
        this.setData({ additions, error: '' })
      }, fail: error => { if (!String(error.errMsg).includes('cancel')) this.setData({ error: '选择照片失败，请检查相机或相册权限。' }) },
    })
  },
  removeAddition(e) { if (!this.data.busy) this.setData({ additions: this.data.additions.filter((_, index) => index !== Number(e.currentTarget.dataset.index)) }) },
  preview(e) {
    const paths = [...this.data.photos, ...this.data.additions].map(photo => photo.path).filter(Boolean)
    if (e.currentTarget.dataset.path) wx.previewImage({ current: e.currentTarget.dataset.path, urls: paths })
  },
  save() {
    if (this.data.busy || !this.data.detail) return
    const payload = processPayload(this.data)
    if (!payload.factory || (payload.actual_completed && !payload.performed_at)
      || (payload.actual_completed && !this.data.detail.actual_completed && String(payload.output_weight).trim() === '')) {
      this.setData({ error: !payload.factory ? '本工序尚未填写加工厂，请在工作台填写后再录入。' : '请选择实际加工日期；补录完工时须填写产出重量。' }); return
    }
    const content = this.data.detail.actual_completed ? '保存本次加工的更正资料？已有加工进度保持不变。' : payload.actual_completed ? '确认补录并完成本次加工？原二维码将自动进入下一道工序。' : '保存本次加工照片？'
    wx.showModal({ title: '保存加工资料', content, success: result => {
      if (result.confirm) this.run(async () => {
        const saved = await api.saveProcess(this.url, payload, this.data.additions)
        this.setData(prepareProcess(saved))
        wx.showToast({ title: '加工资料已保存', icon: 'success' })
        wx.navigateBack()
      })
    } })
  },
  back() { if (!this.data.busy) wx.navigateBack() },
})
