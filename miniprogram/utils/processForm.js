const { reviewDate, chinaDate } = require('./reviewForm')

function prepareProcess(detail) {
  const record = detail.record || {}
  return {
    detail,
    form: {
      factory: detail.factory, actual_completed: detail.actual_completed,
      performed_at: reviewDate(record.performed_at), operator: record.operator || '',
      input_weight: record.input_weight ?? detail.expected_input_weight ?? '',
      output_weight: record.output_weight ?? '', note: record.note || '',
    },
    fields: Object.entries(detail.values).map(([key, value]) => ({ key, label: detail.field_labels[key] || key,
      original: value ?? '', value: value ?? '', shapeIndex: ['', 'round', 'rectangle'].indexOf(value || ''),
    })),
    photos: detail.photos.map(photo => ({ ...photo })), additions: [], maxDate: chinaDate(),
    loss: processLoss(record.input_weight ?? detail.expected_input_weight, record.output_weight),
  }
}

function processLoss(input, output) {
  if (input == null || input === '' || output == null || output === '' || !Number.isFinite(Number(input)) || !Number.isFinite(Number(output))) return '未记录'
  return (Number(input) - Number(output)).toFixed(3)
}

function processPayload(data) {
  return { ...data.form, revision: data.detail.revision,
    values: Object.fromEntries(data.fields.map(field => [field.key, field.value])),
    removed_photo_ids: data.photos.filter(photo => photo.removed).map(photo => photo.id),
  }
}

// 小程序的 uploadFile 单次只能传一个文件；将多张补图放在同一次请求中，沿用工作台的原子保存接口。
function utf8(text) {
  const bytes = []
  encodeURIComponent(text).replace(/%([0-9A-F]{2})|([^%])/g, (_, hex, char) => { bytes.push(hex ? parseInt(hex, 16) : char.charCodeAt(0)); return '' })
  return new Uint8Array(bytes)
}

function imageType(bytes) {
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'jpeg'
  if ([137, 80, 78, 71, 13, 10, 26, 10].every((byte, i) => bytes[i] === byte)) return 'png'
  if (String.fromCharCode(...bytes.slice(0, 4)) === 'RIFF' && String.fromCharCode(...bytes.slice(8, 12)) === 'WEBP') return 'webp'
  throw new Error('补图仅支持 PNG、JPG、WebP，请重新选择。')
}

function processMultipart(payload, files) {
  if (files.length > 8 || files.some(file => !file.byteLength || file.byteLength > 10 * 1024 * 1024)
    || files.reduce((total, file) => total + file.byteLength, 0) > 30 * 1024 * 1024) {
    throw new Error('每次最多补充8张图片，单张10MB，总计30MB。')
  }
  const boundary = '----GuoxinProcess' + Date.now().toString(16) + Math.random().toString(16).slice(2)
  const parts = [utf8('--' + boundary + '\r\nContent-Disposition: form-data; name="payload"\r\n\r\n' + JSON.stringify(payload) + '\r\n')]
  files.forEach((file, index) => {
    const bytes = new Uint8Array(file)
    const type = imageType(bytes)
    parts.push(utf8('--' + boundary + '\r\nContent-Disposition: form-data; name="photos"; filename="photo-' + index + '.' + type + '"\r\nContent-Type: image/' + type + '\r\n\r\n'), bytes, utf8('\r\n'))
  })
  parts.push(utf8('--' + boundary + '--\r\n'))
  const result = new Uint8Array(parts.reduce((total, part) => total + part.length, 0))
  let offset = 0
  parts.forEach(part => { result.set(part, offset); offset += part.length })
  return { data: result.buffer, contentType: 'multipart/form-data; boundary=' + boundary }
}

module.exports = { prepareProcess, processPayload, processMultipart, processLoss }
