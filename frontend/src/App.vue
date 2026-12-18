<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { AlertOctagon, RotateCcw, Upload } from 'lucide-vue-next'
import AppHeader from './components/AppHeader.vue'
import UploadZone from './components/UploadZone.vue'
import LiveProgressPanel from './components/LiveProgressPanel.vue'
import VerdictBanner from './components/VerdictBanner.vue'
import DocumentViewer from './components/DocumentViewer.vue'
import AuditPanel from './components/AuditPanel.vue'
import {
  checkApiHealth,
  fetchAuditResult,
  fetchContractPreview,
  getPollConfig,
  triggerAuditProcess,
  uploadContractFile,
} from './api/client'
import {
  loadRecentContracts,
  removeRecentContract,
  saveRecentContract,
} from './utils/sessionHistory'

// Trạng thái kết nối & phiên làm việc
const apiHealthy = ref(null)
const checkingHealth = ref(false)
const recentContracts = ref(loadRecentContracts())

// Trạng thái hợp đồng đang xem hoặc đang thẩm định
const viewMode = ref('upload') // 'upload' | 'processing' | 'done' | 'error'
const activeContractId = ref(null)
const activeFileName = ref('')
const auditResult = ref(null)
const liveTraceLog = ref([])
const elapsedSeconds = ref(0)
const timedOut = ref(false)
const submitting = ref(false)
const reprocessing = ref(false)
const errorMessage = ref('')

// Trạng thái bản chiếu tài liệu & đồng bộ chọn trường 2 chiều
const selectedField = ref(null)
const previewData = ref(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewCache = new Map()

// Bộ điều khiển vòng lặp polling và bộ đếm thời gian
let pollTimerId = null
let clockTimerId = null
let pollStartedAt = 0
let activePollToken = 0
let previewRequestSeq = 0

const hasActiveContract = computed(() => viewMode.value !== 'upload')

function stopPolling() {
  activePollToken += 1
  if (pollTimerId !== null) {
    clearTimeout(pollTimerId)
    pollTimerId = null
  }
  if (clockTimerId !== null) {
    clearInterval(clockTimerId)
    clockTimerId = null
  }
}

async function refreshHealth() {
  checkingHealth.value = true
  try {
    apiHealthy.value = await checkApiHealth()
  } finally {
    checkingHealth.value = false
  }
}

function resetToUpload() {
  stopPolling()
  viewMode.value = 'upload'
  activeContractId.value = null
  activeFileName.value = ''
  auditResult.value = null
  liveTraceLog.value = []
  elapsedSeconds.value = 0
  timedOut.value = false
  errorMessage.value = ''
  selectedField.value = null
  previewData.value = null
  previewError.value = ''
  previewLoading.value = false
}

function persistRecent(contractId, fileName, status, overallResult) {
  recentContracts.value = saveRecentContract({
    contractId,
    fileName,
    status,
    overallResult,
  })
}

function handleRemoveRecent(contractId) {
  recentContracts.value = removeRecentContract(contractId)
}

async function loadPreview(contractId, fieldName = null, { force = false } = {}) {
  if (!contractId) return
  const cacheKey = `${contractId}::${fieldName || '__ALL__'}`
  if (!force && previewCache.has(cacheKey)) {
    previewError.value = ''
    previewLoading.value = false
    previewData.value = previewCache.get(cacheKey)
    return
  }

  const reqId = ++previewRequestSeq
  previewLoading.value = true
  previewError.value = ''
  try {
    const data = await fetchContractPreview(contractId, { fieldName })
    if (reqId !== previewRequestSeq) return
    previewCache.set(cacheKey, data)
    previewData.value = data
  } catch (err) {
    if (reqId !== previewRequestSeq) return
    previewError.value = err?.message || 'Không thể tải bản chiếu tài liệu.'
  } finally {
    if (reqId === previewRequestSeq) {
      previewLoading.value = false
    }
  }
}

function handleFieldSelection(fieldName) {
  selectedField.value = fieldName || null
  if (activeContractId.value) {
    loadPreview(activeContractId.value, selectedField.value)
  }
}

function startPolling(contractId) {
  stopPolling()
  const myToken = ++activePollToken
  const { intervalMs, timeoutMs } = getPollConfig()

  pollStartedAt = Date.now()
  elapsedSeconds.value = 0
  timedOut.value = false
  errorMessage.value = ''
  viewMode.value = 'processing'

  clockTimerId = setInterval(() => {
    elapsedSeconds.value = (Date.now() - pollStartedAt) / 1000
  }, 500)

  async function pollOnce() {
    if (myToken !== activePollToken) return

    try {
      const result = await fetchAuditResult(contractId, { includeTrace: true })
      if (myToken !== activePollToken) return

      liveTraceLog.value = Array.isArray(result.trace_log) ? result.trace_log : []

      if (result.status === 'DONE') {
        stopPolling()
        auditResult.value = result
        viewMode.value = 'done'
        selectedField.value = null
        persistRecent(contractId, activeFileName.value, 'DONE', result.overall_result)
        loadPreview(contractId, null)
        return
      }

      if (result.status === 'FAILED') {
        stopPolling()
        auditResult.value = result
        viewMode.value = 'error'
        errorMessage.value =
          result.error_message || 'Quá trình thẩm định hợp đồng gặp sự cố không xác định.'
        persistRecent(contractId, activeFileName.value, 'FAILED', null)
        return
      }

      const elapsedMs = Date.now() - pollStartedAt
      if (elapsedMs >= timeoutMs) {
        stopPolling()
        timedOut.value = true
        return
      }

      pollTimerId = setTimeout(pollOnce, intervalMs)
    } catch (err) {
      if (myToken !== activePollToken) return
      stopPolling()
      viewMode.value = 'error'
      errorMessage.value = err?.message || 'Mất kết nối với máy chủ thẩm định.'
    }
  }

  pollOnce()
}

async function handleSubmitFile(file) {
  if (!file || submitting.value) return
  stopPolling()
  submitting.value = true
  errorMessage.value = ''
  previewCache.clear()
  previewData.value = null
  selectedField.value = null
  liveTraceLog.value = []

  try {
    const uploaded = await uploadContractFile(file)
    const contractId = Number(uploaded.contract_id)
    activeContractId.value = contractId
    activeFileName.value = uploaded.file_name || file.name

    await triggerAuditProcess(contractId)
    persistRecent(contractId, activeFileName.value, 'PROCESSING', null)
    startPolling(contractId)
  } catch (err) {
    viewMode.value = 'error'
    errorMessage.value = err?.message || 'Không thể gửi hợp đồng lên máy chủ.'
  } finally {
    submitting.value = false
  }
}

async function handleOpenContract({ contractId, fileName }) {
  const id = Number(contractId)
  if (!Number.isInteger(id) || id <= 0) return

  stopPolling()
  errorMessage.value = ''
  timedOut.value = false
  activeContractId.value = id
  activeFileName.value = fileName || `Hồ sơ #${id}`
  selectedField.value = null
  previewData.value = null

  try {
    const result = await fetchAuditResult(id, { includeTrace: true })
    liveTraceLog.value = Array.isArray(result.trace_log) ? result.trace_log : []

    if (result.status === 'DONE') {
      auditResult.value = result
      viewMode.value = 'done'
      persistRecent(id, activeFileName.value, 'DONE', result.overall_result)
      loadPreview(id, null)
    } else if (result.status === 'PROCESSING') {
      startPolling(id)
    } else if (result.status === 'FAILED') {
      auditResult.value = result
      viewMode.value = 'error'
      errorMessage.value =
        result.error_message || `Hồ sơ #${id} đã thất bại trong lần thẩm định trước.`
    } else {
      // Hồ sơ mới ở trạng thái UPLOADED -> tự kích hoạt thẩm định
      await triggerAuditProcess(id)
      startPolling(id)
    }
  } catch (err) {
    viewMode.value = 'error'
    errorMessage.value = err?.message || `Không thể tải hồ sơ #${id} từ máy chủ.`
  }
}

async function handleReprocess() {
  if (!activeContractId.value || reprocessing.value) return
  reprocessing.value = true
  errorMessage.value = ''
  selectedField.value = null
  previewData.value = null
  liveTraceLog.value = []

  // Xóa cache preview của hợp đồng này vì kết quả trích xuất mới có thể thay đổi highlight
  for (const key of Array.from(previewCache.keys())) {
    if (key.startsWith(`${activeContractId.value}::`)) {
      previewCache.delete(key)
    }
  }

  try {
    await triggerAuditProcess(activeContractId.value)
    startPolling(activeContractId.value)
  } catch (err) {
    viewMode.value = 'error'
    errorMessage.value = err?.message || 'Không thể chạy lại thẩm định cho hồ sơ này.'
  } finally {
    reprocessing.value = false
  }
}

onMounted(() => {
  refreshHealth()
})

onBeforeUnmount(() => {
  stopPolling()
})
</script>

<template>
  <div class="flex min-h-screen flex-col bg-slate-50 text-slate-900">
    <AppHeader
      :api-healthy="apiHealthy"
      :checking-health="checkingHealth"
      :has-active-contract="hasActiveContract"
      :recent-contracts="recentContracts"
      :active-contract-id="activeContractId"
      @check-health="refreshHealth"
      @new-audit="resetToUpload"
      @open-contract="handleOpenContract"
      @remove-recent="handleRemoveRecent"
    />

    <main class="mx-auto w-full max-w-[1520px] flex-1 px-4 py-5 sm:px-6 lg:px-8">
      <!-- Màn hình 1: Tải hợp đồng lên -->
      <UploadZone
        v-if="viewMode === 'upload'"
        :submitting="submitting"
        :api-healthy="apiHealthy"
        :recent-contracts="recentContracts"
        @submit-file="handleSubmitFile"
        @open-contract="handleOpenContract"
      />

      <!-- Màn hình 2: Theo dõi tiến độ trực tiếp -->
      <LiveProgressPanel
        v-else-if="viewMode === 'processing'"
        :contract-id="activeContractId"
        :file-name="activeFileName"
        :trace-log="liveTraceLog"
        :elapsed-seconds="elapsedSeconds"
        :timed-out="timedOut"
        @retry-poll="startPolling(activeContractId)"
      />

      <!-- Màn hình 3: Kết quả thẩm định 2 cột (Bản chiếu tài liệu + Bảng thẩm định đa tab) -->
      <template v-else-if="viewMode === 'done' && auditResult">
        <VerdictBanner
          :contract-id="activeContractId"
          :file-name="activeFileName"
          :overall-result="auditResult.overall_result"
          :fields="auditResult.fields || []"
          :audit-items="auditResult.audit_items || []"
          :retry-count="Number(auditResult.retry_count || 0)"
          :completed-at="auditResult.completed_at"
          :reprocessing="reprocessing"
          @reprocess="handleReprocess"
          @new-audit="resetToUpload"
        />

        <div class="grid grid-cols-1 items-start gap-5 lg:grid-cols-12">
          <!-- Cột trái (7/12): Bản chiếu toàn bộ hợp đồng tô sáng 2 màu -->
          <div class="lg:col-span-7">
            <DocumentViewer
              :key="activeContractId"
              :preview="previewData"
              :loading="previewLoading"
              :error="previewError"
              :fields="auditResult.fields || []"
              :selected-field="selectedField"
              @update:selected-field="handleFieldSelection"
              @retry-preview="loadPreview(activeContractId, selectedField, { force: true })"
            />
          </div>

          <!-- Cột phải (5/12): Bảng thẩm định đa tab -->
          <div class="lg:col-span-5">
            <AuditPanel
              :key="activeContractId"
              :fields="auditResult.fields || []"
              :audit-items="auditResult.audit_items || []"
              :trace-log="auditResult.trace_log || []"
              :selected-field="selectedField"
              @select-field="handleFieldSelection"
            />
          </div>
        </div>
      </template>

      <!-- Màn hình xử lý sự cố -->
      <section v-else-if="viewMode === 'error'" class="mx-auto max-w-2xl py-10">
        <div class="rounded-2xl border border-red-200 bg-white p-6 shadow-xs sm:p-8">
          <div class="flex items-start gap-4">
            <div class="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-red-100 text-red-700">
              <AlertOctagon class="h-6 w-6" />
            </div>
            <div class="min-w-0 flex-1">
              <h2 class="text-lg font-bold text-slate-900">Không thể hoàn tất thẩm định hợp đồng</h2>
              <p v-if="activeContractId" class="mt-0.5 text-xs text-slate-500">
                {{ activeFileName }} · Hồ sơ #{{ activeContractId }}
              </p>
              <div class="mt-3 rounded-xl border border-red-100 bg-red-50/70 p-3.5 text-sm leading-relaxed text-red-900">
                {{ errorMessage || 'Đã xảy ra lỗi ngoài dự kiến trong quá trình xử lý.' }}
              </div>

              <div class="mt-5 flex flex-wrap items-center gap-2.5">
                <button
                  v-if="activeContractId"
                  type="button"
                  class="inline-flex items-center gap-1.5 rounded-lg bg-navy-800 px-4 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-navy-700"
                  :disabled="reprocessing"
                  @click="handleReprocess"
                >
                  <RotateCcw class="h-3.5 w-3.5" :class="{ 'animate-spin': reprocessing }" />
                  <span>Thử thẩm định lại</span>
                </button>
                <button
                  type="button"
                  class="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 shadow-2xs transition-colors hover:bg-slate-50"
                  @click="resetToUpload"
                >
                  <Upload class="h-3.5 w-3.5" />
                  <span>Tải hợp đồng khác</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>

    <!-- Chân trang ngắn gọn -->
    <footer class="border-t border-slate-200/80 bg-white/70 py-3">
      <div
        class="mx-auto flex max-w-[1520px] flex-wrap items-center justify-between gap-2 px-4 text-xs text-slate-500 sm:px-6 lg:px-8"
      >
        <span>Hệ thống Thẩm định &amp; Trích xuất Thông tin Hợp đồng</span>
        <span>Kiểm chứng trích dẫn bằng mã nguồn · Đối soát dữ liệu đối tác tự động</span>
      </div>
    </footer>
  </div>
</template>
