<template>
  <el-dialog
    v-model="open"
    :title="position ? '导入学期岗位减免' : '教师花名册预检'"
    width="min(920px, 95vw)"
    append-to-body
    :show-close="!busy"
    :close-on-click-modal="false"
    :close-on-press-escape="!busy"
    @closed="reset"
  >
    <p class="import-intro">
      {{ position ? '填写「导入数据」页。按教务核定的本学期减免值导入，职务名称仅供查阅。' : '上传花名册核对字段，查看重复工号、未映射职称和人员性质。此入口只生成报告，不创建账号或档案。' }}
    </p>
    <div class="file-controls">
      <label for="wfit-import-file">Excel 文件</label>
      <input
        id="wfit-import-file"
        type="file"
        accept=".xlsx,.xls"
        :disabled="busy || unresolved"
        @change="selectFile"
      >
      <el-button
        v-if="position"
        :disabled="!!busy"
        @click="downloadTemplate"
      >
        下载岗位减免模板
      </el-button>
    </div>
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      :closable="false"
      show-icon
    />
    <section
      v-if="receipt"
      aria-live="polite"
    >
      <h3>导入回执</h3>
      <p>批次 {{ receipt.batchId }} · 成功 {{ receipt.successCount }} · 跳过 {{ receipt.skipCount }} · 失败 {{ receipt.failCount }}</p>
      <p v-if="receipt.failCount">
        请仅修正并重传失败行，已成功的行已写入。
      </p>
      <el-table
        v-if="receipt.errors?.length"
        :data="receipt.errors"
        max-height="280"
      >
        <el-table-column
          prop="rowIndex"
          label="源行号"
          width="100"
        />
        <el-table-column
          prop="message"
          label="失败原因"
          show-overflow-tooltip
        />
      </el-table>
    </section>
    <section
      v-else-if="preview"
      aria-live="polite"
    >
      <h3>预检结果</h3>
      <p>{{ position ? '批次 ' + preview.batchId + ' · ' : '' }}共 {{ preview.totalCount ?? preview.totalRows }} 行 · {{ position ? '待确认' : '字段通过' }} {{ preview.readyCount }} · 需修正 {{ preview.blockedCount }}</p>
      <p
        v-if="position"
        class="import-intro"
      >
        同一批次中，同一教师同一学期已有一条写入时，后续重复行将跳过。不同来源的有效减免累计，汇总阶段按当期 G11 规则封顶，默认 180 学时。
      </p>
      <template v-else>
        <p>非空工号 {{ preview.uniqueUserCodes }} 个 · 重复工号 {{ preview.duplicateCodes?.join('、') || '无' }}</p>
        <p>未映射职称 {{ preview.unresolvedTitles?.join('、') || '无' }} · 待确认岗位 {{ preview.unresolvedNatures?.join('、') || '无' }}</p>
        <p>院部行数 {{ counts(preview.deptCounts) }} · 岗位行数 {{ counts(preview.employmentTypeCounts) }}</p>
        <p v-if="preview.sensitiveHeaders?.length">
          已忽略的敏感列表头 {{ preview.sensitiveHeaders.join('、') }}
        </p>
      </template>
      <ul
        v-if="preview.warnings?.length"
        class="import-warnings"
      >
        <li
          v-for="(warning, index) in preview.warnings"
          :key="index"
        >
          {{ warning }}
        </li>
      </ul>
      <el-table
        :data="preview.rows"
        stripe
        max-height="320"
        empty-text="没有可预检的数据行"
      >
        <el-table-column
          prop="rowNo"
          label="源行号"
          width="84"
        />
        <el-table-column
          prop="userCode"
          label="教师工号"
          min-width="110"
          show-overflow-tooltip
        />
        <el-table-column
          prop="userName"
          label="教师姓名"
          min-width="110"
          show-overflow-tooltip
        />
        <template v-if="position">
          <el-table-column
            prop="position.semester"
            label="学年学期"
            width="142"
          />
          <el-table-column
            prop="position.positionWorkload"
            label="减免学时"
            width="100"
          />
        </template>
        <el-table-column
          label="结果"
          width="96"
        >
          <template #default="{ row }">
            <el-tag :type="row.status === 'READY' ? 'success' : 'warning'">
              {{ row.status === 'READY' ? '通过' : '需修正' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          prop="errorMessage"
          label="异常说明"
          min-width="190"
          show-overflow-tooltip
        />
      </el-table>
    </section>
    <template #footer>
      <el-button
        :disabled="!!busy"
        @click="open = false"
      >
        关闭
      </el-button>
      <el-button
        v-if="errorRows.length"
        :disabled="!!busy"
        @click="downloadErrors"
      >
        下载错误清单
      </el-button>
      <el-button
        v-if="!receipt && !unresolved"
        :loading="busy === 'preview'"
        :disabled="!file || !!busy"
        type="primary"
        @click="runPreview"
      >
        运行预检
      </el-button>
      <el-button
        v-if="position && preview"
        :loading="busy === 'confirm'"
        :disabled="!confirmRequest || !!busy"
        type="success"
        @click="runConfirm"
      >
        {{ unresolved ? '重试确认同一批次' : '确认导入' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { saveAs } from 'file-saver'
import { previewRoleAssignment, confirmRoleAssignment } from '@/api/system/roleAssignment'
import { previewTeacherProfile } from '@/api/system/teacherProfile'
import { download } from '@/utils/request'
import { positionConfirmRequest, errorRowsCsv } from '@/utils/importPreview'

const props = defineProps({ position: Boolean })
const emit = defineEmits(['imported'])
const open = defineModel({ type: Boolean, default: false })
const file = ref(null)
const preview = ref(null)
const receipt = ref(null)
const busy = ref('')
const error = ref('')
const unresolved = ref(false)
const consumed = ref(false)
const confirmRequest = computed(() => positionConfirmRequest(preview.value, consumed.value))
const errorRows = computed(() => receipt.value
  ? receipt.value.errors || []
  : (preview.value?.rows || []).filter(row => row.status === 'BLOCKED'))

function reset() {
  if (unresolved.value && !consumed.value) return
  file.value = null
  preview.value = null
  receipt.value = null
  error.value = ''
  unresolved.value = false
  consumed.value = false
}
function selectFile(event) {
  reset()
  const selected = event.target.files?.[0]
  if (!selected) return
  if (!/\.(xlsx|xls)$/i.test(selected.name) || selected.size === 0 || selected.size > 10 * 1024 * 1024) {
    error.value = '请选择非空的 .xlsx 或 .xls 文件，大小不超过 10 MB。'
    event.target.value = ''
    return
  }
  file.value = selected
}
function counts(values) {
  return Object.entries(values || {}).map(([label, count]) => `${label} ${count}`).join('、') || '无'
}
function downloadTemplate() {
  return download('system/roleAssignment/importTemplate', {}, '岗位减免导入模板.xlsx')
}
function downloadErrors() {
  saveAs(new Blob([errorRowsCsv(errorRows.value)], { type: 'text/csv;charset=utf-8' }), '导入错误清单.csv')
}
async function runPreview() {
  if (busy.value || !file.value || unresolved.value) return
  busy.value = 'preview'
  error.value = ''
  preview.value = null
  receipt.value = null
  consumed.value = false
  try {
    const response = await (props.position ? previewRoleAssignment(file.value) : previewTeacherProfile(file.value))
    preview.value = response.data
  } catch (cause) {
    error.value = cause.message || '预检失败，请检查文件后重试。'
  } finally {
    busy.value = ''
  }
}
async function runConfirm() {
  const command = confirmRequest.value
  if (busy.value || !command) return
  busy.value = 'confirm'
  error.value = ''
  try {
    const response = await confirmRoleAssignment(command)
    receipt.value = response.data
    unresolved.value = false
    consumed.value = true
    preview.value = null
    emit('imported')
  } catch (cause) {
    if (typeof cause.code === 'number') {
      consumed.value = true
      error.value = `${cause.message}。请核对批次 ${command.batchId} 的实际结果后再操作。`
    } else {
      unresolved.value = true
      error.value = `未收到批次 ${command.batchId} 的确认结果。可用同一批次重试，切勿直接重传文件。`
    }
    ElMessage.warning(error.value)
  } finally {
    busy.value = ''
  }
}
</script>

<style scoped>
.import-intro { color: var(--el-text-color-regular); line-height: 1.6; }
.file-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin: 16px 0; }
.import-warnings { max-height: 120px; overflow: auto; padding-left: 20px; }
</style>
