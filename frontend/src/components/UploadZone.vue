<script setup>
import { ref } from 'vue'
import {
  UploadCloud,
  FileText,
  FileCheck2,
  X,
  ArrowRight,
  ShieldCheck,
  ScanSearch,
  Database,
  AlertCircle,
  Clock,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-vue-next'
import { formatFileSize, formatOverallResult, formatTimestamp } from '../utils/formatters'

const MAX_SIZE_BYTES = 10 * 1024 * 1024
const ALLOWED_EXTENSIONS = ['.pdf', '.docx']

const props = defineProps({
  submitting: {
    type: Boolean,
    default: false,
  },
  apiHealthy: {
    type: Boolean,
    default: null,
  },
  recentContracts: {
    type: Array,
    default: () => [],
  },
})

const emit = defineEmits(['submit-file', 'open-contract'])

const fileInputRef = ref(null)
const selectedFile = ref(null)
const isDragging = ref(false)
const validationError = ref('')

function validateAndSetFile(file) {
  validationError.value = ''
  if (!file) return

  const lowerName = String(file.name || '').toLowerCase()
  const hasValidExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext))
  if (!hasValidExt) {
    validationError.value = 'Định dạng tệp chưa được hỗ trợ. Vui lòng chọn hợp đồng định dạng PDF hoặc DOCX.'
    selectedFile.value = null
    return
  }

  if (file.size > MAX_SIZE_BYTES) {
    validationError.value = `Dung lượng tệp (${formatFileSize(file.size)}) vượt quá giới hạn tối đa 10 MB.`
    selectedFile.value = null
    return
  }

  selectedFile.value = file
}

function handleFileInputChange(event) {
  const file = event.target.files?.[0]
  validateAndSetFile(file)
  event.target.value = ''
}

function handleDrop(event) {
  isDragging.value = false
  const file = event.dataTransfer?.files?.[0]
  validateAndSetFile(file)
}

function openFileDialog() {
  fileInputRef.value?.click()
}

function clearFile() {
  selectedFile.value = null
  validationError.value = ''
}

function handleStartAudit() {
  if (!selectedFile.value || props.submitting) return
  emit('submit-file', selectedFile.value)
}

function getFileExtension(name) {
  if (!name) return ''
  const parts = String(name).split('.')
  return parts.length > 1 ? parts.pop().toUpperCase() : ''
}

function statusPillClasses(overallResult) {
  const tone = formatOverallResult(overallResult).tone
  if (tone === 'success') return 'bg-emerald-50 text-emerald-800 border-emerald-200'
  if (tone === 'warning') return 'bg-amber-50 text-amber-800 border-amber-200'
  if (tone === 'danger') return 'bg-red-50 text-red-800 border-red-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}
</script>

<template>
  <section class="mx-auto max-w-4xl py-6 sm:py-10">
    <!-- Phần mở đầu gọn gàng, đáng tin cậy theo phong cách LegalTech -->
    <div class="mb-8 text-center">
      <div
        class="mb-3 inline-flex items-center gap-2 rounded-full border border-navy-200 bg-navy-50 px-3.5 py-1 text-xs font-semibold text-navy-800"
      >
        <ShieldCheck class="h-3.5 w-3.5" />
        <span>Kiểm chứng trích dẫn 2 lớp bằng mã thuần · Không suy đoán ảo</span>
      </div>
      <h2 class="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
        Thẩm định hợp đồng &amp; đối soát dữ liệu đối tác
      </h2>
      <p class="mx-auto mt-2.5 max-w-2xl text-sm leading-relaxed text-slate-600 sm:text-base">
        Tải lên tệp hợp đồng PDF (có lớp văn bản) hoặc Word (DOCX). Hệ thống tự động trích xuất 7 nhóm thông tin
        trọng yếu, xác minh từng đoạn trích dẫn trên văn bản gốc và đối soát trực tiếp với cơ sở dữ liệu đối tác.
      </p>
    </div>

    <!-- Cảnh báo nếu máy chủ chưa sẵn sàng -->
    <div
      v-if="apiHealthy === false"
      class="mb-5 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
    >
      <AlertCircle class="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
      <div>
        <p class="font-semibold">Không thể kết nối tới máy chủ thẩm định</p>
        <p class="mt-0.5 text-xs text-red-700">
          Vui lòng bảo đảm dịch vụ API đang hoạt động ở cổng 8000 trước khi tải hợp đồng lên.
        </p>
      </div>
    </div>

    <!-- Khu vực kéo thả tải tệp hợp đồng -->
    <div class="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs sm:p-7">
      <input
        ref="fileInputRef"
        type="file"
        accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        class="hidden"
        @change="handleFileInputChange"
      />

      <div
        role="button"
        tabindex="0"
        class="group flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-all duration-150"
        :class="
          isDragging
            ? 'border-navy-600 bg-navy-50/70'
            : selectedFile
              ? 'border-emerald-300 bg-emerald-50/30'
              : 'border-slate-300 bg-slate-50/60 hover:border-navy-400 hover:bg-navy-50/30'
        "
        @click="openFileDialog"
        @keydown.enter.prevent="openFileDialog"
        @keydown.space.prevent="openFileDialog"
        @dragenter.prevent="isDragging = true"
        @dragover.prevent="isDragging = true"
        @dragleave.prevent="isDragging = false"
        @drop.prevent="handleDrop"
      >
        <div
          class="mb-3.5 flex h-14 w-14 items-center justify-center rounded-2xl transition-colors"
          :class="
            selectedFile
              ? 'bg-emerald-100 text-emerald-700'
              : 'bg-white text-navy-800 shadow-xs ring-1 ring-slate-200 group-hover:bg-navy-800 group-hover:text-white'
          "
        >
          <FileCheck2 v-if="selectedFile" class="h-7 w-7" :stroke-width="1.75" />
          <UploadCloud v-else class="h-7 w-7" :stroke-width="1.75" />
        </div>

        <p class="text-sm font-semibold text-slate-900 sm:text-base">
          {{ selectedFile ? 'Đã sẵn sàng tệp hợp đồng — nhấn để đổi tệp khác' : 'Kéo thả hợp đồng vào đây hoặc nhấn để chọn tệp' }}
        </p>
        <p class="mt-1 text-xs text-slate-500 sm:text-sm">
          Hỗ trợ <span class="font-semibold text-slate-700">PDF</span> (có lớp chữ) và
          <span class="font-semibold text-slate-700">DOCX</span> · Dung lượng tối đa 10 MB
        </p>
      </div>

      <!-- Thông báo lỗi kiểm tra tệp -->
      <div
        v-if="validationError"
        class="mt-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
      >
        <AlertCircle class="h-4 w-4 shrink-0 text-red-600" />
        <span>{{ validationError }}</span>
      </div>

      <!-- Thẻ thông tin tệp đã chọn + Nút hành động -->
      <div
        v-if="selectedFile"
        class="mt-5 flex flex-col items-stretch justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50/80 p-4 sm:flex-row sm:items-center"
      >
        <div class="flex min-w-0 items-center gap-3">
          <div
            class="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white font-mono text-xs font-bold text-navy-800 shadow-2xs"
          >
            {{ getFileExtension(selectedFile.name) }}
          </div>
          <div class="min-w-0">
            <p class="truncate text-sm font-semibold text-slate-900">{{ selectedFile.name }}</p>
            <p class="mt-0.5 text-xs text-slate-500 tabular-nums">
              {{ formatFileSize(selectedFile.size) }} · Sẵn sàng tải lên và thẩm định
            </p>
          </div>
        </div>

        <div class="flex items-center justify-end gap-2">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
            :disabled="submitting"
            @click="clearFile"
          >
            <X class="h-4 w-4" />
            <span>Bỏ chọn</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-2 rounded-lg bg-navy-800 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-navy-700 disabled:cursor-not-allowed disabled:opacity-60"
            :disabled="submitting"
            @click="handleStartAudit"
          >
            <span>{{ submitting ? 'Đang gửi hợp đồng...' : 'Bắt đầu thẩm định' }}</span>
            <ArrowRight class="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>

    <!-- 3 trụ cột cốt lõi giải thích quy trình cho người dùng / hội đồng -->
    <div class="mt-7 grid grid-cols-1 gap-4 sm:grid-cols-3">
      <div class="rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
        <div class="mb-2.5 flex h-9 w-9 items-center justify-center rounded-lg bg-navy-50 text-navy-800">
          <ScanSearch class="h-4.5 w-4.5" />
        </div>
        <h3 class="text-sm font-semibold text-slate-900">1. Trích xuất đa tác vụ</h3>
        <p class="mt-1 text-xs leading-relaxed text-slate-600">
          Tách biệt trích xuất thông tin các bên và điều khoản hợp đồng, luôn đính kèm câu văn nguyên văn từ tài liệu.
        </p>
      </div>

      <div class="rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
        <div class="mb-2.5 flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
          <ShieldCheck class="h-4.5 w-4.5" />
        </div>
        <h3 class="text-sm font-semibold text-slate-900">2. Kiểm chứng 2 lớp mã thuần</h3>
        <p class="mt-1 text-xs leading-relaxed text-slate-600">
          Thuật toán đối chiếu trực tiếp đoạn trích dẫn trên văn bản gốc và kiểm tra giá trị nằm đúng trong trích dẫn, tự định vị số trang.
        </p>
      </div>

      <div class="rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
        <div class="mb-2.5 flex h-9 w-9 items-center justify-center rounded-lg bg-amber-50 text-amber-700">
          <Database class="h-4.5 w-4.5" />
        </div>
        <h3 class="text-sm font-semibold text-slate-900">3. Đối soát đối tác &amp; hạn mức</h3>
        <p class="mt-1 text-xs leading-relaxed text-slate-600">
          Đối chiếu Bên B với danh mục đối tác chuẩn để phát hiện sai mã số thuế, sai người đại diện, vượt hạn mức hoặc mâu thuẫn nội tại.
        </p>
      </div>
    </div>

    <!-- Hồ sơ thẩm định gần đây (mở lại nhanh trong phiên) -->
    <div v-if="recentContracts.length > 0" class="mt-8">
      <div class="mb-3 flex items-center justify-between">
        <h3 class="text-xs font-semibold tracking-wider text-slate-500 uppercase">
          Hồ sơ thẩm định gần đây
        </h3>
        <span class="text-xs text-slate-400">Nhấn để mở lại bản chiếu &amp; báo cáo</span>
      </div>
      <div class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        <button
          v-for="item in recentContracts.slice(0, 4)"
          :key="item.contractId"
          type="button"
          class="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition-all hover:border-navy-300 hover:shadow-xs"
          @click="emit('open-contract', { contractId: item.contractId, fileName: item.fileName })"
        >
          <div class="flex min-w-0 items-center gap-3">
            <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
              <FileText class="h-4 w-4" />
            </div>
            <div class="min-w-0">
              <p class="truncate text-sm font-semibold text-slate-800">{{ item.fileName }}</p>
              <p class="mt-0.5 text-xs text-slate-400 tabular-nums">
                Hồ sơ #{{ item.contractId }} · {{ formatTimestamp(item.updatedAt) }}
              </p>
            </div>
          </div>
          <span
            class="inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold"
            :class="statusPillClasses(item.overallResult)"
          >
            <CheckCircle2 v-if="item.overallResult === 'CLEAN'" class="h-3 w-3" />
            <AlertTriangle v-else-if="item.overallResult === 'NEEDS_REVIEW'" class="h-3 w-3" />
            <AlertCircle v-else-if="item.overallResult === 'DISCREPANCY_FOUND'" class="h-3 w-3" />
            <Clock v-else class="h-3 w-3" />
            {{ formatOverallResult(item.overallResult).shortLabel }}
          </span>
        </button>
      </div>
    </div>
  </section>
</template>
