<script setup>
import { ref, computed } from 'vue'
import {
  FileCheck2,
  AlertTriangle,
  Activity,
  CheckCircle2,
  AlertOctagon,
  MinusCircle,
  ChevronDown,
  ChevronUp,
  Copy,
  Check,
  MapPin,
  Crosshair,
  ShieldCheck,
  Sparkles,
  Database,
  Cpu,
  ArrowRight,
} from 'lucide-vue-next'
import {
  buildEvidenceSegments,
  formatAuditError,
  formatFieldName,
  formatFieldStatus,
  formatFieldValue,
  formatLocation,
  formatMatchScore,
  formatTraceTimeline,
  humanizeTechnicalText,
  isRequiredField,
  sortFieldsByBusinessOrder,
} from '../utils/formatters'

const props = defineProps({
  fields: {
    type: Array,
    default: () => [],
  },
  auditItems: {
    type: Array,
    default: () => [],
  },
  traceLog: {
    type: Array,
    default: () => [],
  },
  selectedField: {
    type: String,
    default: null,
  },
})

const emit = defineEmits(['select-field'])

// Tự ưu tiên mở tab Cảnh báo nếu có sai lệch để chuyên viên chú ý ngay, hoặc Thông tin trích xuất nếu sạch
const activeTab = ref(props.auditItems.length > 0 ? 'alerts' : 'fields')
const expandedFields = ref({})
const copiedField = ref(null)

const sortedFields = computed(() => sortFieldsByBusinessOrder(props.fields))
const timelineSteps = computed(() => formatTraceTimeline(props.traceLog))

const fieldMap = computed(() => {
  const map = {}
  for (const field of props.fields) {
    if (field?.name) map[field.name] = field
  }
  return map
})

function toggleExpandEvidence(fieldName) {
  expandedFields.value = {
    ...expandedFields.value,
    [fieldName]: !expandedFields.value[fieldName],
  }
}

function handleFieldCardClick(field) {
  if (!field?.name) return
  const hasQuote = Boolean(String(field.quote || '').trim())
  if (!hasQuote) {
    toggleExpandEvidence(field.name)
    return
  }
  if (props.selectedField === field.name) {
    emit('select-field', null)
  } else {
    emit('select-field', field.name)
    expandedFields.value = {
      ...expandedFields.value,
      [field.name]: true,
    }
  }
}

function jumpToAlertField(fieldName) {
  if (!fieldName) return
  emit('select-field', fieldName)
  activeTab.value = 'fields'
  expandedFields.value = {
    ...expandedFields.value,
    [fieldName]: true,
  }
}

async function copyQuote(field) {
  const text = String(field?.quote || '').trim()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copiedField.value = field.name
    setTimeout(() => {
      if (copiedField.value === field.name) copiedField.value = null
    }, 1800)
  } catch {
    // Bỏ qua nếu môi trường không hỗ trợ clipboard
  }
}

function statusPillClasses(tone) {
  if (tone === 'success') return 'border-emerald-200 bg-emerald-50 text-emerald-800'
  if (tone === 'danger') return 'border-red-200 bg-red-50 text-red-800'
  if (tone === 'warning') return 'border-amber-200 bg-amber-50 text-amber-900'
  return 'border-slate-200 bg-slate-100 text-slate-600'
}

function actorPillClasses(actorType) {
  if (actorType === 'ai') return 'border-blue-200 bg-blue-50 text-blue-800'
  if (actorType === 'verifier') return 'border-emerald-200 bg-emerald-50 text-emerald-800'
  if (actorType === 'database') return 'border-indigo-200 bg-indigo-50 text-indigo-800'
  return 'border-slate-200 bg-slate-100 text-slate-700'
}

function isMonospaceField(fieldName) {
  return fieldName === 'party_b_tax_code' || fieldName === 'contract_value' || fieldName === 'effective_date'
}
</script>

<template>
  <section
    class="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs lg:sticky lg:top-20 lg:h-[calc(100vh-104px)]"
  >
    <!-- Thanh chuyển 3 tab thẩm định -->
    <div class="border-b border-slate-200 bg-slate-50/70 px-3 pt-3 sm:px-4">
      <div role="tablist" aria-label="Các mục thẩm định chi tiết" class="grid grid-cols-3 gap-1.5">
        <button
          role="tab"
          type="button"
          :aria-selected="activeTab === 'fields'"
          class="flex items-center justify-center gap-1.5 rounded-t-xl border-x border-t px-2.5 py-2.5 text-xs font-semibold transition-colors sm:text-[13px]"
          :class="
            activeTab === 'fields'
              ? 'border-slate-200 bg-white text-navy-800 shadow-[0_2px_0_0_#ffffff]'
              : 'border-transparent text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
          "
          @click="activeTab = 'fields'"
        >
          <FileCheck2 class="h-4 w-4 shrink-0" />
          <span class="truncate">Thông tin</span>
          <span
            class="rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold tabular-nums"
            :class="activeTab === 'fields' ? 'bg-navy-100 text-navy-800' : 'bg-slate-200/80 text-slate-600'"
          >
            {{ sortedFields.length }}
          </span>
        </button>

        <button
          role="tab"
          type="button"
          :aria-selected="activeTab === 'alerts'"
          class="flex items-center justify-center gap-1.5 rounded-t-xl border-x border-t px-2.5 py-2.5 text-xs font-semibold transition-colors sm:text-[13px]"
          :class="
            activeTab === 'alerts'
              ? 'border-slate-200 bg-white text-navy-800 shadow-[0_2px_0_0_#ffffff]'
              : 'border-transparent text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
          "
          @click="activeTab = 'alerts'"
        >
          <AlertTriangle
            class="h-4 w-4 shrink-0"
            :class="auditItems.length > 0 ? 'text-red-600' : 'text-emerald-600'"
          />
          <span class="truncate">Cảnh báo</span>
          <span
            class="rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold tabular-nums"
            :class="
              auditItems.length > 0
                ? 'bg-red-100 text-red-800'
                : 'bg-emerald-100 text-emerald-800'
            "
          >
            {{ auditItems.length }}
          </span>
        </button>

        <button
          role="tab"
          type="button"
          :aria-selected="activeTab === 'trace'"
          class="flex items-center justify-center gap-1.5 rounded-t-xl border-x border-t px-2.5 py-2.5 text-xs font-semibold transition-colors sm:text-[13px]"
          :class="
            activeTab === 'trace'
              ? 'border-slate-200 bg-white text-navy-800 shadow-[0_2px_0_0_#ffffff]'
              : 'border-transparent text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
          "
          @click="activeTab = 'trace'"
        >
          <Activity class="h-4 w-4 shrink-0" />
          <span class="truncate">Tiến trình</span>
          <span
            class="rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold tabular-nums"
            :class="activeTab === 'trace' ? 'bg-navy-100 text-navy-800' : 'bg-slate-200/80 text-slate-600'"
          >
            {{ timelineSteps.length }}
          </span>
        </button>
      </div>
    </div>

    <!-- Nội dung cuộn độc lập bên trong tab -->
    <div class="custom-scrollbar flex-1 overflow-y-auto p-4 sm:p-5">
      <!-- TAB 1: THÔNG TIN TRÍCH XUẤT & KIỂM CHỨNG -->
      <div v-if="activeTab === 'fields'" class="space-y-3">
        <p class="flex items-center gap-1.5 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          <Crosshair class="h-3.5 w-3.5 shrink-0 text-navy-700" />
          <span>Nhấn vào từng mục bên dưới để lọc và định vị thẳng đoạn bằng chứng trên bản chiếu bên trái.</span>
        </p>

        <div v-if="sortedFields.length === 0" class="py-10 text-center text-sm text-slate-500">
          Chưa có dữ liệu thông tin trích xuất.
        </div>

        <article
          v-for="field in sortedFields"
          :key="field.name"
          class="rounded-xl border transition-all duration-150"
          :class="
            selectedField === field.name
              ? 'border-navy-500 bg-navy-50/45 shadow-xs ring-2 ring-navy-600/15'
              : field.status === 'QUOTE_NOT_FOUND' || field.status === 'VALUE_NOT_IN_QUOTE'
                ? 'border-red-200 bg-red-50/25 hover:border-red-300'
                : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/40'
          "
        >
          <!-- Vùng chính nhấn để chọn highlight -->
          <div
            role="button"
            tabindex="0"
            class="p-3.5"
            @click="handleFieldCardClick(field)"
            @keydown.enter.prevent="handleFieldCardClick(field)"
            @keydown.space.prevent="handleFieldCardClick(field)"
          >
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <h4 class="text-xs font-bold tracking-wide text-slate-700 uppercase">
                  {{ formatFieldName(field.name) }}
                </h4>
                <span
                  v-if="isRequiredField(field.name)"
                  class="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500"
                >
                  Bắt buộc
                </span>
              </div>

              <!-- Nhãn trạng thái kiểm chứng -->
              <span
                class="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold"
                :class="statusPillClasses(formatFieldStatus(field.status).tone)"
                :title="formatFieldStatus(field.status).hint"
              >
                <CheckCircle2 v-if="field.status === 'VERIFIED'" class="h-3 w-3" />
                <AlertOctagon
                  v-else-if="field.status === 'QUOTE_NOT_FOUND' || field.status === 'VALUE_NOT_IN_QUOTE'"
                  class="h-3 w-3"
                />
                <MinusCircle v-else class="h-3 w-3" />
                {{ formatFieldStatus(field.status).label }}
              </span>
            </div>

            <!-- Giá trị trích xuất -->
            <p
              class="mt-2 text-sm font-semibold break-words"
              :class="[
                field.value ? 'text-slate-900' : 'font-normal text-slate-400 italic',
                isMonospaceField(field.name) && field.value ? 'font-mono tabular-nums' : '',
              ]"
            >
              {{ formatFieldValue(field.value, field.name) }}
            </p>

            <!-- Dòng siêu dữ liệu định vị & điểm khớp -->
            <div class="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
              <div class="flex flex-wrap items-center gap-2.5">
                <span class="inline-flex items-center gap-1">
                  <MapPin class="h-3 w-3 text-slate-400" />
                  {{ formatLocation(field.page, field.chunk_id) }}
                </span>
                <span
                  v-if="field.match_score !== null && field.match_score !== undefined"
                  class="font-mono font-medium text-slate-600 tabular-nums"
                >
                  Độ khớp: {{ formatMatchScore(field.match_score) }}
                </span>
              </div>

              <button
                v-if="field.quote || field.evidence_context"
                type="button"
                class="inline-flex items-center gap-1 font-semibold text-navy-700 hover:text-navy-900"
                @click.stop="toggleExpandEvidence(field.name)"
              >
                <span>{{ expandedFields[field.name] ? 'Ẩn trích dẫn' : 'Xem trích dẫn' }}</span>
                <ChevronUp v-if="expandedFields[field.name]" class="h-3.5 w-3.5" />
                <ChevronDown v-else class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <!-- Ngăn mở rộng xem ngữ cảnh tô sáng 2 màu & câu trích dẫn nguyên văn -->
          <div
            v-if="expandedFields[field.name] && (field.quote || field.evidence_context)"
            class="border-t border-slate-200/80 bg-slate-50/80 px-3.5 py-3 text-xs"
          >
            <!-- Đoạn ngữ cảnh tô sáng 2 màu an toàn (không dùng v-html) -->
            <div v-if="buildEvidenceSegments(field.evidence_context, field.value).length > 0" class="mb-2.5">
              <p class="mb-1.5 text-[11px] font-semibold text-slate-600">
                Ngữ cảnh trên tài liệu gốc:
              </p>
              <div class="rounded-lg border border-slate-200 bg-white p-2.5 leading-relaxed text-slate-700">
                <template
                  v-for="(seg, sIdx) in buildEvidenceSegments(field.evidence_context, field.value)"
                  :key="sIdx"
                >
                  <mark
                    v-if="seg.role === 'value'"
                    class="rounded-xs border-b-2 border-emerald-600 bg-[#86efac] px-1 py-0.5 font-bold text-emerald-950"
                    >{{ seg.text }}</mark
                  >
                  <mark
                    v-else-if="seg.role === 'quote'"
                    class="rounded-xs border-b-2 border-amber-600 bg-[#fef08a] px-0.5 py-0.5 text-slate-900"
                    >{{ seg.text }}</mark
                  >
                  <span v-else>{{ seg.text }}</span>
                </template>
              </div>
            </div>

            <!-- Câu trích nguyên văn + nút sao chép -->
            <div v-if="field.quote">
              <div class="mb-1 flex items-center justify-between gap-2">
                <span class="text-[11px] font-semibold text-slate-600">Đoạn trích dẫn nguyên văn:</span>
                <button
                  type="button"
                  class="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
                  @click.stop="copyQuote(field)"
                >
                  <Check v-if="copiedField === field.name" class="h-3 w-3 text-emerald-600" />
                  <Copy v-else class="h-3 w-3" />
                  <span>{{ copiedField === field.name ? 'Đã sao chép' : 'Sao chép' }}</span>
                </button>
              </div>
              <blockquote
                class="rounded-lg border-l-3 border-navy-600 bg-white px-3 py-2 text-xs leading-relaxed text-slate-700 italic"
              >
                "{{ field.quote }}"
              </blockquote>
            </div>
          </div>
        </article>
      </div>

      <!-- TAB 2: CẢNH BÁO ĐỐI SOÁT & KIỂM TRA THỦ CÔNG -->
      <div v-else-if="activeTab === 'alerts'" class="space-y-3">
        <!-- Trạng thái không có cảnh báo -->
        <div
          v-if="auditItems.length === 0"
          class="flex flex-col items-center justify-center rounded-2xl border border-emerald-200 bg-emerald-50/60 px-6 py-10 text-center"
        >
          <div class="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
            <CheckCircle2 class="h-6 w-6" />
          </div>
          <h4 class="text-sm font-bold text-emerald-950">Không phát hiện sai lệch hay cảnh báo nào</h4>
          <p class="mt-1.5 max-w-sm text-xs leading-relaxed text-emerald-800">
            Thông tin đối tác, người đại diện và giá trị hợp đồng đều khớp với cơ sở dữ liệu hệ thống và không có mâu
            thuẫn nội tại.
          </p>
        </div>

        <!-- Danh sách thẻ cảnh báo chi tiết -->
        <article
          v-for="(item, idx) in auditItems"
          :key="`${item.error_type}-${item.field_name || idx}`"
          class="overflow-hidden rounded-xl border bg-white shadow-2xs"
          :class="
            formatAuditError(item.error_type).tone === 'danger'
              ? 'border-red-200'
              : 'border-amber-200'
          "
        >
          <div
            class="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5"
            :class="
              formatAuditError(item.error_type).tone === 'danger'
                ? 'border-red-100 bg-red-50/70'
                : 'border-amber-100 bg-amber-50/70'
            "
          >
            <div class="flex flex-wrap items-center gap-2">
              <span
                class="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold"
                :class="statusPillClasses(formatAuditError(item.error_type).tone)"
              >
                <AlertOctagon
                  v-if="formatAuditError(item.error_type).tone === 'danger'"
                  class="h-3 w-3"
                />
                <AlertTriangle v-else class="h-3 w-3" />
                {{ formatAuditError(item.error_type).label }}
              </span>
              <span class="text-[11px] font-medium text-slate-500">
                {{ formatAuditError(item.error_type).category }}
              </span>
            </div>

            <span v-if="item.field_name" class="text-xs font-semibold text-slate-700">
              {{ formatFieldName(item.field_name) }}
            </span>
          </div>

          <div class="p-4">
            <!-- Bảng so sánh 2 cột: Trong hợp đồng vs Hệ thống kỳ vọng -->
            <div
              v-if="item.extracted_value || item.expected_value"
              class="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2"
            >
              <div class="rounded-lg border border-red-100 bg-red-50/40 p-2.5">
                <p class="text-[10px] font-semibold tracking-wide text-red-700 uppercase">
                  Trong hợp đồng
                </p>
                <p class="mt-1 font-mono text-xs font-semibold break-words text-slate-900 tabular-nums">
                  {{ formatFieldValue(item.extracted_value, item.field_name) }}
                </p>
              </div>
              <div class="rounded-lg border border-emerald-100 bg-emerald-50/40 p-2.5">
                <p class="text-[10px] font-semibold tracking-wide text-emerald-700 uppercase">
                  Dữ liệu hệ thống / Hạn mức
                </p>
                <p class="mt-1 font-mono text-xs font-semibold break-words text-slate-900 tabular-nums">
                  {{ formatFieldValue(item.expected_value, item.field_name) }}
                </p>
              </div>
            </div>

            <!-- Mô tả chi tiết bằng tiếng Việt tự nhiên -->
            <p class="text-xs leading-relaxed text-slate-700">
              {{ humanizeTechnicalText(item.detail) || 'Cần kiểm tra lại thông tin liên quan.' }}
            </p>

            <!-- Nút nhảy nhanh tới bằng chứng trên tài liệu -->
            <div v-if="item.field_name && fieldMap[item.field_name]?.quote" class="mt-3 flex justify-end">
              <button
                type="button"
                class="inline-flex items-center gap-1 rounded-lg border border-navy-200 bg-navy-50 px-2.5 py-1.5 text-xs font-semibold text-navy-800 transition-colors hover:bg-navy-100"
                @click="jumpToAlertField(item.field_name)"
              >
                <Crosshair class="h-3.5 w-3.5" />
                <span>Định vị trên tài liệu</span>
                <ArrowRight class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </article>
      </div>

      <!-- TAB 3: TIẾN TRÌNH THỰC THI HỆ THỐNG -->
      <div v-else class="space-y-4">
        <div class="rounded-xl border border-navy-100 bg-navy-50/50 px-3.5 py-2.5 text-xs leading-relaxed text-navy-900">
          <span class="font-semibold">Phân tách trách nhiệm rõ ràng:</span>
          Các tác vụ AI chỉ thực hiện trích xuất kèm trích dẫn; toàn bộ bước xác minh nguồn, phát hiện mâu thuẫn và đối
          soát cơ sở dữ liệu đều do thuật toán mã thuần quyết định.
        </div>

        <div v-if="timelineSteps.length === 0" class="py-10 text-center text-sm text-slate-500">
          Chưa có dữ liệu nhật ký tiến trình cho hồ sơ này.
        </div>

        <ol v-else class="relative ml-3 space-y-4 border-l-2 border-slate-200 pl-5">
          <li v-for="step in timelineSteps" :key="step.id" class="relative">
            <!-- Điểm nút trên trục thời gian -->
            <span
              class="absolute top-1 -left-[27px] flex h-5 w-5 items-center justify-center rounded-full border-2 border-white font-mono text-[10px] font-bold text-white shadow-2xs"
              :class="
                step.actorType === 'ai'
                  ? 'bg-blue-600'
                  : step.actorType === 'verifier'
                    ? 'bg-emerald-600'
                    : step.actorType === 'database'
                      ? 'bg-indigo-600'
                      : 'bg-slate-600'
              "
            >
              {{ step.stepNumber }}
            </span>

            <div class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex flex-wrap items-center gap-1.5">
                  <h4 class="text-xs font-bold text-slate-900">{{ step.title }}</h4>
                  <span
                    class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold"
                    :class="actorPillClasses(step.actorType)"
                  >
                    <Sparkles v-if="step.actorType === 'ai'" class="h-2.5 w-2.5" />
                    <ShieldCheck v-else-if="step.actorType === 'verifier'" class="h-2.5 w-2.5" />
                    <Database v-else-if="step.actorType === 'database'" class="h-2.5 w-2.5" />
                    <Cpu v-else class="h-2.5 w-2.5" />
                    {{ step.actorLabel }}
                  </span>
                </div>
                <span v-if="step.time" class="font-mono text-[10px] text-slate-400 tabular-nums">
                  {{ step.time }}
                </span>
              </div>

              <p class="mt-1.5 text-xs leading-relaxed text-slate-600">{{ step.summary }}</p>

              <div v-if="step.decision" class="mt-2 flex items-center gap-1.5">
                <span class="text-[10px] font-semibold tracking-wide text-slate-400 uppercase">Kết quả bước:</span>
                <span class="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                  {{ step.decision }}
                </span>
              </div>
            </div>
          </li>
        </ol>
      </div>
    </div>
  </section>
</template>
