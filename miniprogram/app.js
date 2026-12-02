const { launchToken } = require('./utils/photoEntry')
App({
  globalData: { pendingToken: '' },
  onShow(options) {
    const token = launchToken(options.query)
    if (!token) return
    this.globalData.pendingToken = token
    const pages = getCurrentPages()
    const current = pages[pages.length - 1]
    if (current && current.consumeEntry) current.consumeEntry()
  },
})
