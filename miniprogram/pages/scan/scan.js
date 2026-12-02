const { serverBase } = require('../../utils/photoApi')
const { API_BASE_URL } = require('../../config')
const { parseEntry, launchToken } = require('../../utils/photoEntry')
Page({
  data: { serverUrl: '', successMessage: '', fixedServer: !!API_BASE_URL },
  onLoad(options) {
    const token = launchToken(options)
    if (token) getApp().globalData.pendingToken = token
  },
  onShow() {
    this.setData({ serverUrl: serverBase(), successMessage: getApp().globalData.uploadSuccess || '' })
    getApp().globalData.uploadSuccess = ''
    this.consumeEntry()
  },
  consumeEntry() {
    const app = getApp()
    if (!app.globalData.pendingToken || !serverBase() || this.opening) return
    const token = app.globalData.pendingToken
    app.globalData.pendingToken = ''
    this.goMaterial(token)
  },
  onServerInput(e) { this.setData({ serverUrl: e.detail.value }) },
  saveServer() {
    if (this.data.fixedServer) return
    const url = this.data.serverUrl.trim().replace(/\/+$/, '')
    if (!/^https?:\/\/[^/?#\s]+$/.test(url)) { wx.showToast({ title: '请输入服务器地址，不含路径', icon: 'none' }); return }
    wx.setStorageSync('serverBaseUrl', url)
    wx.showToast({ title: '地址已保存', icon: 'success' })
    this.consumeEntry()
  },
  openAdmin() {
    wx.navigateTo({ url: '/pages/admin/admin', fail: () => {
      wx.showToast({ title: '管理页未加载，请重新编译或更新小程序', icon: 'none', duration: 4000 })
    } })
  },
  scanCode() {
    wx.scanCode({ scanType: ['qrCode'], success: res => {
      const token = parseEntry(res.result)
      if (token) this.goMaterial(token)
      else wx.showToast({ title: '请扫描平台的材料二维码', icon: 'none' })
    }, fail: err => { if (!String(err.errMsg).includes('cancel')) wx.showToast({ title: '扫码失败，请重试', icon: 'none' }) } })
  },
  goMaterial(token) {
    this.setData({ successMessage: '' })
    if (!serverBase()) {
      getApp().globalData.pendingToken = token
      wx.showToast({ title: '请先设置服务器地址', icon: 'none' }); return
    }
    if (this.opening) return
    this.opening = true
    wx.navigateTo({ url: '/pages/material/material?token=' + token, complete: () => { this.opening = false } })
  },
})
