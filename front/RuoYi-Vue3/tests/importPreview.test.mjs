import test from 'node:test'
import assert from 'node:assert/strict'
import { positionConfirmRequest } from '../src/utils/importPreview.js'

const ready = { importType: 'POSITION_WORKLOAD', batchId: 17, readyCount: 2, blockedCount: 0, confirmToken: 'token' }
test('confirmation uses only the server-issued batch and token', () => {
  assert.deepEqual(positionConfirmRequest(ready), { batchId: 17, confirmToken: 'token', updateSupport: false })
})
test('foreign, empty, blocked and already consumed previews cannot be confirmed', () => {
  for (const change of [
    { importType: 'TEACHING_TASK' },
    { readyCount: 0 },
    { blockedCount: 1 },
    { confirmToken: '' }
  ]) {
    assert.equal(positionConfirmRequest({ ...ready, ...change }), null)
  }
  assert.equal(positionConfirmRequest(ready, true), null)
})
