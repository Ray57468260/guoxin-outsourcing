const api = require('../../utils/adminApi')
const { prepareReview } = require('../../utils/reviewForm')
const { workspaceTree } = require('../../utils/adminTree')
const { parseEntry } = require('../../utils/photoEntry')
Page({
  data: { user: null, username: '', password: '', captchaId: '', captchaImage: '', captchaAnswer: '', busy: false, error: '', items: [], page: 1, hasMore: false, material: null, selectedSequence: 0, selectedLabel: '', review: null, checked: false, passwordRequired: false, newPassword: '', currentPassword: '' },
  onLoad() { this.restore() },
  onShow() { if (this.editorOpened) { this.editorOpened = false; this.data.review ? this.reloadReview() : this.refresh() } },
  onPageScroll(e) { if (!this.data.material && !this.data.review) this.treeScrollTop = e.scrollTop },
  onUnload() { this.closed = true },
  input(e) { this.setData({ [e.currentTarget.dataset.key]: e.detail.value }) },
  async run(action) {
    if (this.data.busy) return
    this.setData({ busy: true, error: '' })
    try { await action() } catch (error) {
      this.setData({ error: error.message })
      if (error.statusCode === 401) {
        this.clearWorkspace()
        try { await this.loadCaptcha() } catch (captchaError) { this.setData({ error: error.message + ' ' + captchaError.message }) }
      }
    } finally { if (!this.closed) this.setData({ busy: false }) }
  },
  async acceptUser(user) {
    if (!user) return
    if (user.role !== 'admin') { api.clearSession(); throw new Error('管理端仅管理员可用，请使用管理员账号登录。') }
    this.setData({ user, passwordRequired: !!user.must_change_password })
    if (!user.must_change_password) await this.fetchQueue(1)
  },
  async loadCaptcha() {
    this.setData({ captchaId: '', captchaImage: '', captchaAnswer: '' })
    const captcha = await api.request('/auth/captcha/')
    if (!this.closed) this.setData({ captchaId: captcha.captcha_id, captchaImage: captcha.image })
  },
  refreshCaptcha() { return this.run(() => this.loadCaptcha()) },
  captchaImageError() { this.setData({ captchaId: '', captchaImage: '', error: '验证码图片加载失败，请点击换一张。' }) },
  restore() { return this.run(async () => {
    const session = await api.request('/auth/session/')
    try { await this.acceptUser(session.user) }
    finally { if (!this.data.user) await this.loadCaptcha() }
  }) },
  login() { return this.run(async () => {
    if (!this.data.username.trim() || !this.data.password) throw new Error('请填写管理员账号和密码。')
    if (!this.data.captchaId || !this.data.captchaAnswer.trim()) throw new Error('请填写图形验证码。')
    await api.request('/auth/session/')
    const password = this.data.password
    this.setData({ password: '' })
    try {
      const session = await api.request('/auth/login/', { method: 'POST', data: { username: this.data.username, password,
        captcha_id: this.data.captchaId, captcha_answer: this.data.captchaAnswer.trim() } })
      await this.acceptUser(session.user)
      this.setData({ captchaId: '', captchaImage: '', captchaAnswer: '' })
    } catch (error) {
      try { await this.loadCaptcha() } catch (captchaError) { error.message += ' ' + captchaError.message }
      throw error
    }
  }) },
  changePassword() { return this.run(async () => {
    const result = await api.request('/auth/password/', { method: 'POST', data: { old_password: this.data.currentPassword, password: this.data.newPassword } })
    this.setData({ currentPassword: '', newPassword: '' })
    await this.acceptUser(result.user)
  }) },
  logout() { return this.run(async () => {
    await api.request('/auth/logout/', { method: 'POST' })
    api.clearSession(); this.clearWorkspace()
    await this.loadCaptcha()
  }) },
  clearWorkspace() {
    this.orders = []; this.materials = []; this.expandedOrders = new Set(); this.expandedSteps = new Set()
    this.setData({ user: null, items: [], review: null, material: null, checked: false, selectedSequence: 0, selectedLabel: '', captchaId: '', captchaImage: '', captchaAnswer: '' })
  },
  async fetchQueue(page) {
    const result = await api.request('/outsourcing/workspace/')
    const tree = workspaceTree(result)
    this.orders = tree.orders; this.materials = tree.materials
    const material = this.data.material ? this.materials.find(item => item.id === this.data.material.id) || null : null
    this.setData({ material, selectedLabel: material?.route.find(step => step.sequence === this.data.selectedSequence)?.label || '' })
    this.renderOrders(page)
  },
  renderOrders(page = this.data.page) {
    this.expandedOrders = this.expandedOrders || new Set()
    this.expandedSteps = this.expandedSteps || new Set()
    const orders = this.orders || []
    const currentPage = Math.min(page, Math.max(1, Math.ceil(orders.length / 20)))
    this.setData({ items: orders.slice((currentPage - 1) * 20, currentPage * 20).map(order => ({ ...order,
      expanded: this.expandedOrders.has(order.id),
      steps: this.expandedOrders.has(order.id) ? order.steps.map(step => ({ ...step,
        expanded: this.expandedSteps.has(step.id), count: step.materials.length,
        materials: this.expandedSteps.has(step.id) ? step.materials : [],
      })) : [],
      stepCount: order.steps.length,
    })), page: currentPage, hasMore: currentPage * 20 < orders.length })
  },
  toggleOrder(e) {
    if (this.data.busy) return
    const id = e.currentTarget.dataset.id
    this.expandedOrders.has(id) ? this.expandedOrders.delete(id) : this.expandedOrders.add(id)
    this.renderOrders()
  },
  toggleStep(e) {
    if (this.data.busy) return
    const id = e.currentTarget.dataset.id
    this.expandedSteps.has(id) ? this.expandedSteps.delete(id) : this.expandedSteps.add(id)
    this.renderOrders()
  },
  selectMaterial(id, sequence) {
    const material = (this.materials || []).find(item => item.id === id)
    if (!material) throw new Error('该材料不在当前订单中，请刷新后重试。')
    const selected = material.route.find(step => step.sequence === sequence)
      || material.route.find(step => step.is_current_step) || material.route[material.route.length - 1]
    this.expandedOrders.add(material.order_id)
    if (selected) this.expandedSteps.add(material.order_id + ':' + selected.sequence)
    const orderIndex = this.orders.findIndex(order => order.id === material.order_id)
    this.renderOrders(Math.floor(Math.max(0, orderIndex) / 20) + 1)
    this.setData({ material, selectedSequence: selected?.sequence || 0, selectedLabel: selected?.label || '', error: '' })
    wx.pageScrollTo({ scrollTop: 0, duration: 0 })
  },
  openMaterial(e) {
    if (!this.data.busy) this.selectMaterial(e.currentTarget.dataset.id, Number(e.currentTarget.dataset.sequence))
  },
  scanMaterial() {
    if (this.data.busy || !this.data.user || this.data.passwordRequired || this.scanning) return
    this.scanning = true
    wx.scanCode({ scanType: ['qrCode'], success: result => {
      const token = parseEntry(result.result)
      if (!token) { this.setData({ error: '请扫描平台的材料二维码。' }); return }
      this.run(async () => {
        const found = await api.request('/outsourcing/material-scan/', { method: 'POST', data: { token } })
        await this.fetchQueue(this.data.page)
        this.treeScrollTop = 0
        this.selectMaterial(found.ingot_id)
      })
    }, fail: error => {
      if (!String(error.errMsg).includes('cancel')) this.setData({ error: '扫码失败，请重试。' })
    }, complete: () => { this.scanning = false } })
  },
  backMaterials() {
    if (this.data.busy) return
    this.setData({ material: null, error: '' }, () => wx.pageScrollTo({ scrollTop: this.treeScrollTop || 0, duration: 0 }))
  },
  adjustProgress() {
    if (this.data.busy || !this.data.material) return
    wx.navigateTo({ url: '/pages/progress/progress?ingot=' + encodeURIComponent(this.data.material.id),
      success: () => { this.editorOpened = true },
      fail: () => { this.setData({ error: '无法打开进度调整页，请重新编译小程序。' }) },
    })
  },
  openStep(e) {
    if (this.data.busy || !this.data.material) return
    const step = this.data.material.route.find(item => item.sequence === Number(e.currentTarget.dataset.sequence))
    if (!step) return
    if (step.is_current_step && step.review_id && !step.actual_completed) return this.openReview({ currentTarget: { dataset: { id: step.review_id } } })
    this.navigateProcess(this.data.material.id, step.sequence)
  },
  refresh() { return this.run(() => this.fetchQueue(this.data.page)) },
  previous() { if (this.data.page > 1) return this.run(() => this.fetchQueue(this.data.page - 1)) },
  next() { if (this.data.hasMore) return this.run(() => this.fetchQueue(this.data.page + 1)) },
  async showReview(review) {
    this.setData({ review: prepareReview(review), checked: false })
    for (let index = 0; index < review.photos.length; index++) {
      const paths = await Promise.all(review.photos[index].urls.map(url => api.photo(url)))
      if (this.closed) return
      this.setData({ ['review.photos[' + index + '].paths']: paths })
    }
  },
  openReview(e) { return this.run(async () => {
    const id = e.currentTarget.dataset.id
    let review = await api.request('/outsourcing/photo-reviews/' + id + '/')
    await this.showReview(review)
    if (review.upload_group && !review.confirmed && review.is_current_step && !review.confirm_block_reason.includes('未传齐') && review.photos.some(photo => !photo.recognized)) {
      review = await api.request('/outsourcing/photo-reviews/' + id + '/', { method: 'POST', data: { action: 'recognize' } })
      await this.showReview(review)
    }
  }) },
  reloadReview() { return this.run(async () => { await this.showReview(await api.request('/outsourcing/photo-reviews/' + this.data.review.id + '/')) }) },
  editProcess() {
    if (this.data.busy || !this.data.review) return
    const review = this.data.review
    this.navigateProcess(review.ingot_id, review.sequence)
  },
  navigateProcess(ingotId, sequence) {
    wx.navigateTo({ url: '/pages/process-edit/process-edit?ingot=' + encodeURIComponent(ingotId) + '&sequence=' + sequence,
      success: () => { this.editorOpened = true },
      fail: () => { this.setData({ error: '无法打开编辑页，请重新编译小程序后重试。' }) },
    })
  },
  recognize() { return this.run(async () => {
    if (this.data.review.readOnly) return
    this.setData({ checked: false })
    const pending = this.data.review.photos.filter(photo => !photo.recognized)
    let result
    for (const photo of pending) {
      result = await api.request('/outsourcing/photo-reviews/' + this.data.review.id + '/', {
        method: 'POST', data: { action: 'recognize', capture_id: photo.capture_id },
      })
      this.setData({ review: prepareReview(result) })
    }
    result = result || await api.request('/outsourcing/photo-reviews/' + this.data.review.id + '/')
    await this.showReview(result)
  }) },
  fieldInput(e) {
    if (this.data.busy || this.data.review.readOnly || this.data.review.confirmed) return
    this.setData({ ['review.fields[' + e.currentTarget.dataset.index + '].value']: e.detail.value, checked: false })
  },
  reviewInput(e) { if (!this.data.busy && !this.data.review.readOnly && !this.data.review.confirmed) this.setData({ ['review.' + e.currentTarget.dataset.key]: e.detail.value, checked: false }) },
  setPerformedDate(e) {
    const review = this.data.review
    if (this.data.busy || !review || review.readOnly || review.confirmed) return
    const date = e.detail.value
    this.setData({ 'review.performedDate': date, 'review.performed_at': date, checked: false })
  },
  check(e) { if (!this.data.busy && this.data.review.can_confirm) this.setData({ checked: e.detail.value.includes('confirmed') }) },
  confirm() {
    if (this.data.busy || !this.data.checked || !this.data.review.can_confirm) return
    if (!this.data.review.performed_at || (!this.data.review.upload_group && !String(this.data.review.output_weight || '').trim())) {
      this.setData({ error: '请填写核实后的产出重量，并选择实际加工日期。' })
      return
    }
    wx.showModal({ title: '确认加工记录', content: this.data.review.upload_group ? '确认本次实际加工数量和参数？只累计本次根数，全部数量完成后再推进整道工序。' : '确认表格内容无误并推进下一道工序？原二维码将自动进入下一道工序。', success: result => {
      if (!result.confirm) return
      this.run(async () => {
        const review = this.data.review
        const values = Object.fromEntries(review.fields.map(field => [field.key, field.value]))
        await api.request('/outsourcing/photo-reviews/' + review.id + '/', { method: 'POST', data: {
          action: 'confirm', confirm: true, revision: review.revision, values, output_weight: review.output_weight, performed_at: review.performed_at,
          input_weight: review.input_weight, target_quantity: review.target_quantity,
        } })
        this.setData({ review: null, checked: false })
        await this.fetchQueue(this.data.page)
        wx.showToast({ title: '已确认并更新工序', icon: 'success' })
      })
    } })
  },
  preview(e) { wx.previewImage({ current: e.currentTarget.dataset.path, urls: this.data.review.photos.flatMap(photo => photo.paths || []) }) },
  back() { if (!this.data.busy) { this.setData({ review: null, checked: false }); this.refresh() } },
})
