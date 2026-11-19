export function positionConfirmRequest(preview, consumed = false) {
  if (consumed || preview?.importType !== 'POSITION_WORKLOAD' ||
      !Number.isSafeInteger(preview.batchId) || preview.batchId <= 0 ||
      preview.readyCount <= 0 || preview.blockedCount !== 0 || !preview.confirmToken) {
    return null
  }
  return { batchId: preview.batchId, confirmToken: preview.confirmToken, updateSupport: false }
}

export function errorRowsCsv(rows) {
  const safeCell = value => {
    const text = String(value ?? '')
    const safe = /^[\s]*[=+@-]|^[\t\r\n]/.test(text) ? '\'' + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }
  const records = [
    ['源行号', '教师工号', '教师姓名', '异常说明'],
    ...rows.map(row => [row.rowNo ?? row.rowIndex, row.userCode, row.userName, row.errorMessage ?? row.message])
  ]
  return '\ufeff' + records.map(cells => cells.map(safeCell).join(',')).join('\r\n')
}
