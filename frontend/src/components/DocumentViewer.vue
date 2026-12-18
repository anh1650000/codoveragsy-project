<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import {
  FileText,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  ChevronLeft,
  ChevronRight,
  Layers,
  BookOpen,
  Filter,
  X,
  AlertCircle,
  RefreshCw,
  Crosshair,
} from 'lucide-vue-next'
import { formatFieldName, sortFieldsByBusinessOrder } from '../utils/formatters'

const props = defineProps({
  preview: {
    type: Object,
    default: null,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  error: {
    type: String,
    default: '',
  },
  fields: {
    type: Array,
    default: () => [],
  },
  selectedField: {
    type: String,
    default: null,
  },
})

const emit = defineEmits(['update:selectedField', 'retry-preview'])

const pdfViewMode = ref('scroll') // 'scroll' | 'single'
const currentPage = ref(1)
const zoomPercent = ref(100)
const scrollContainerRef = ref(null)
const docxContainerRef = ref(null)

const highlightableFields = computed(() =>
  sortFieldsByBusinessOrder(props.fields).filter((f) => String(f?.quote || '').trim().length > 0),
)

const fileType = computed(() => props.preview?.file_type || null)
const pages = computed(() => props.preview?.pages || [])
const totalPages = computed(() => Number(props.preview?.total_pages || pages.value.length || 0))

const matchedPages = computed(() =>
  pages.value
    .filter((p) => Array.isArray(p?.matched_fields) && p.matched_fields.length > 0)
    .map((p) => Number(p.page)),
)

const visiblePdfPages = computed(() => {
  if (fileType.value !== 'pdf') return []
  if (pdfViewMode.value === 'single') {
    return pages.value.filter((p) => Number(p.page) === Number(currentPage.value))
  }
  return pages.value
})

const activeFieldObj = computed(() =>
  props.fields.find((f) => f?.name === props.selectedField) || null,
)

function zoomOut() {
  zoomPercent.value = Math.max(70, zoomPercent.value - 15)
}

function zoomIn() {
  zoomPercent.value = Math.min(160, zoomPercent.value + 15)
}

function resetZoom() {
  zoomPercent.value = 100
}

function selectFieldFilter(value) {
  emit('update:selectedField', value || null)
}

async function jumpToPage(pageNo) {
  const safePage = Math.max(1, Math.min(totalPages.value || 1, Number(pageNo)))
  currentPage.value = safePage
  if (pdfViewMode.value === 'scroll') {
    await nextTick()
    const target = scrollContainerRef.value?.querySelector(`[data-pdf-page="${safePage}"]`)
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }
}

async function scrollToDocxHighlight() {
  await nextTick()
  const root = docxContainerRef.value
  if (!root) return
  const target = root.querySelector('mark[data-hl="value"]') || root.querySelector('mark[data-hl="quote"]')
  if (target) {
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
}

function formatMatchedFieldNames(names) {
  if (!Array.isArray(names) || names.length === 0) return ''
  return names.map((n) => formatFieldName(n)).join(', ')
}

// Khi đổi bộ lọc hoặc tải xong preview mới, tự động định vị tới trang/đoạn có tô sáng
watch(
  () => [props.preview, props.selectedField],
  async () => {
    if (!props.preview) return
    if (fileType.value === 'pdf') {
      const targetPage =
        activeFieldObj.value?.page && Number(activeFieldObj.value.page) <= totalPages.value
          ? Number(activeFieldObj.value.page)
          : matchedPages.value[0] || 1
      currentPage.value = targetPage
      if (props.selectedField && pdfViewMode.value === 'scroll') {
        await jumpToPage(targetPage)
      }
    } else if (fileType.value === 'docx' && props.selectedField) {
      await scrollToDocxHighlight()
    }
  },
  { flush: 'post' },
)
</script>

<template>
  <section
    class="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs lg:sticky lg:top-20 lg:h-[calc(100vh-104px)]"
  >
    <!-- Thanh tiêu đề & chú giải 2 màu -->
    <div class="border-b border-slate-200 bg-slate-50/70 px-4 py-3.5 sm:px-5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <div class="flex h-8 w-8 items-center justify-center rounded-lg bg-navy-800/10 text-navy-800">
            <FileText class="h-4 w-4" />
          </div>
          <div>
            <h3 class="text-sm font-bold text-slate-900">Bản chiếu tài liệu gốc</h3>
            <p class="text-[11px] text-slate-500">
              <template v-if="fileType === 'pdf'">
                Tài liệu PDF · {{ totalPages }} trang
                <template v-if="matchedPages.length > 0">
                  · Có bằng chứng tại trang {{ matchedPages.join(', ') }}
                </template>
              </template>
              <template v-else-if="fileType === 'docx'">
                Tài liệu Word đầy đủ (giữ nguyên bảng biểu)
              </template>
              <template v-else>Đang chuẩn bị bản chiếu tài liệu...</template>
            </p>
          </div>
        </div>

        <!-- Chú giải 2 màu đồng bộ với backend -->
        <div class="flex flex-wrap items-center gap-2 text-[11px] font-medium text-slate-700">
          <span
            class="inline-flex items-center gap-1.5 rounded-md border border-amber-300/80 bg-[#fef08a] px-2 py-0.5 text-slate-900"
          >
            <span class="h-2 w-2 rounded-full bg-amber-600" />
            Trích dẫn nguồn
          </span>
          <span
            class="inline-flex items-center gap-1.5 rounded-md border border-emerald-400/80 bg-[#86efac] px-2 py-0.5 font-semibold text-emerald-950"
          >
            <span class="h-2 w-2 rounded-full bg-emerald-700" />
            Giá trị trích xuất
          </span>
        </div>
      </div>

      <!-- Bộ lọc trường tô sáng + thanh điều khiển phóng to / chuyển trang -->
      <div class="mt-3 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <!-- Bộ lọc chọn trường -->
        <div class="flex min-w-0 flex-1 items-center gap-2">
          <div class="relative min-w-0 flex-1">
            <Filter class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <select
              :value="selectedField || ''"
              aria-label="Lọc tô sáng theo trường thông tin"
              class="w-full truncate rounded-lg border border-slate-300 bg-white py-1.5 pr-8 pl-8 text-xs font-medium text-slate-800 shadow-2xs transition-colors hover:border-slate-400 focus:border-navy-600 focus:ring-2 focus:ring-navy-600/20 focus:outline-none"
              @change="selectFieldFilter($event.target.value)"
            >
              <option value="">Tất cả trường đã xác minh ({{ highlightableFields.length }})</option>
              <option v-for="field in highlightableFields" :key="field.name" :value="field.name">
                {{ formatFieldName(field.name) }}{{ field.page ? ` — Trang ${field.page}` : '' }}
              </option>
            </select>
          </div>

          <button
            v-if="selectedField"
            type="button"
            class="inline-flex shrink-0 items-center gap-1 rounded-lg border border-navy-200 bg-navy-50 px-2.5 py-1.5 text-xs font-semibold text-navy-800 transition-colors hover:bg-navy-100"
            title="Hiển thị lại tất cả các trường"
            @click="selectFieldFilter(null)"
          >
            <X class="h-3.5 w-3.5" />
            <span>Bỏ lọc</span>
          </button>
        </div>

        <!-- Công cụ xem PDF hoặc DOCX -->
        <div class="flex flex-wrap items-center gap-2">
          <!-- Chế độ cuộn / từng trang (chỉ PDF) -->
          <div
            v-if="fileType === 'pdf' && totalPages > 1"
            class="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-semibold"
          >
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md px-2 py-1 transition-colors"
              :class="
                pdfViewMode === 'scroll'
                  ? 'bg-white text-navy-800 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              "
              @click="pdfViewMode = 'scroll'"
            >
              <Layers class="h-3.5 w-3.5" />
              <span>Tất cả</span>
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md px-2 py-1 transition-colors"
              :class="
                pdfViewMode === 'single'
                  ? 'bg-white text-navy-800 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              "
              @click="pdfViewMode = 'single'"
            >
              <BookOpen class="h-3.5 w-3.5" />
              <span>Từng trang</span>
            </button>
          </div>

          <!-- Phóng to / Thu nhỏ -->
          <div class="inline-flex items-center rounded-lg border border-slate-200 bg-white text-xs shadow-2xs">
            <button
              type="button"
              class="p-1.5 text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900 disabled:opacity-40"
              :disabled="zoomPercent <= 70"
              aria-label="Thu nhỏ"
              @click="zoomOut"
            >
              <ZoomOut class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              class="border-x border-slate-200 px-2 py-1 font-mono text-[11px] font-semibold text-slate-700 tabular-nums hover:bg-slate-50"
              title="Đặt lại 100%"
              @click="resetZoom"
            >
              {{ zoomPercent }}%
            </button>
            <button
              type="button"
              class="p-1.5 text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900 disabled:opacity-40"
              :disabled="zoomPercent >= 160"
              aria-label="Phóng to"
              @click="zoomIn"
            >
              <ZoomIn class="h-3.5 w-3.5" />
            </button>
          </div>

          <!-- Nút cuộn nhanh tới đoạn tô sáng cho DOCX -->
          <button
            v-if="fileType === 'docx'"
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition-colors hover:bg-slate-50"
            @click="scrollToDocxHighlight"
          >
            <Crosshair class="h-3.5 w-3.5 text-navy-700" />
            <span>Tới bằng chứng</span>
          </button>
        </div>
      </div>

      <!-- Thanh chọn nhanh trang PDF (hiển thị chấm nhấn ở trang có bằng chứng) -->
      <div
        v-if="fileType === 'pdf' && totalPages > 1"
        class="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 pt-2.5"
      >
        <div class="flex flex-wrap items-center gap-1">
          <button
            v-for="p in pages"
            :key="p.page"
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[11px] font-semibold transition-colors tabular-nums"
            :class="
              Number(currentPage) === Number(p.page)
                ? 'border-navy-700 bg-navy-800 text-white'
                : p.matched_fields?.length
                  ? 'border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100'
                  : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-100'
            "
            :title="
              p.matched_fields?.length
                ? `Trang ${p.page} có bằng chứng: ${formatMatchedFieldNames(p.matched_fields)}`
                : `Chuyển tới trang ${p.page}`
            "
            @click="jumpToPage(p.page)"
          >
            <span>Tr.{{ p.page }}</span>
            <span
              v-if="p.matched_fields?.length"
              class="h-1.5 w-1.5 rounded-full"
              :class="Number(currentPage) === Number(p.page) ? 'bg-amber-300' : 'bg-amber-500'"
            />
          </button>
        </div>

        <!-- Điều hướng trang trước / sau khi ở chế độ từng trang -->
        <div v-if="pdfViewMode === 'single'" class="flex items-center gap-1">
          <button
            type="button"
            class="inline-flex items-center rounded-md border border-slate-200 bg-white p-1 text-slate-600 hover:bg-slate-50 disabled:opacity-40"
            :disabled="currentPage <= 1"
            aria-label="Trang trước"
            @click="jumpToPage(currentPage - 1)"
          >
            <ChevronLeft class="h-3.5 w-3.5" />
          </button>
          <span class="px-1.5 font-mono text-[11px] font-medium text-slate-600 tabular-nums">
            {{ currentPage }}/{{ totalPages }}
          </span>
          <button
            type="button"
            class="inline-flex items-center rounded-md border border-slate-200 bg-white p-1 text-slate-600 hover:bg-slate-50 disabled:opacity-40"
            :disabled="currentPage >= totalPages"
            aria-label="Trang sau"
            @click="jumpToPage(currentPage + 1)"
          >
            <ChevronRight class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>

    <!-- Nội dung tài liệu -->
    <div
      ref="scrollContainerRef"
      class="custom-scrollbar relative flex-1 overflow-auto bg-slate-100/90 p-4 sm:p-5"
    >
      <!-- Trạng thái đang kết xuất bản chiếu -->
      <div v-if="loading" class="flex min-h-[420px] flex-col items-center justify-center gap-3 text-center">
        <div class="flex h-12 w-12 items-center justify-center rounded-2xl bg-white shadow-xs ring-1 ring-slate-200">
          <RefreshCw class="h-5 w-5 animate-spin text-navy-700" />
        </div>
        <div>
          <p class="text-sm font-semibold text-slate-800">Đang kết xuất tài liệu và tô sáng bằng chứng...</p>
          <p class="mt-0.5 text-xs text-slate-500">Vui lòng chờ trong giây lát</p>
        </div>
      </div>

      <!-- Trạng thái lỗi tải bản chiếu -->
      <div
        v-else-if="error"
        class="flex min-h-[360px] flex-col items-center justify-center gap-3 rounded-xl border border-red-200 bg-red-50/70 p-6 text-center"
      >
        <AlertCircle class="h-8 w-8 text-red-600" />
        <div class="max-w-md">
          <p class="text-sm font-semibold text-red-900">Không thể hiển thị bản chiếu tài liệu</p>
          <p class="mt-1 text-xs text-red-700">{{ error }}</p>
        </div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-semibold text-red-700 shadow-2xs ring-1 ring-red-200 hover:bg-red-50"
          @click="emit('retry-preview')"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          <span>Thử tải lại</span>
        </button>
      </div>

      <!-- Hiển thị các trang PDF -->
      <div v-else-if="fileType === 'pdf' && visiblePdfPages.length > 0" class="space-y-5">
        <article
          v-for="pageItem in visiblePdfPages"
          :key="pageItem.page"
          :data-pdf-page="pageItem.page"
          class="mx-auto overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-sm transition-all"
          :style="{ width: `${zoomPercent}%`, maxWidth: zoomPercent <= 100 ? '100%' : 'none' }"
        >
          <div
            class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/80 px-3.5 py-2 text-[11px]"
          >
            <span class="font-mono font-semibold text-slate-600 tabular-nums">
              Trang {{ pageItem.page }} / {{ totalPages }}
            </span>
            <span
              v-if="pageItem.matched_fields?.length"
              class="inline-flex items-center gap-1 rounded-full bg-amber-100/80 px-2 py-0.5 font-medium text-amber-900"
            >
              Bằng chứng: {{ formatMatchedFieldNames(pageItem.matched_fields) }}
            </span>
          </div>
          <div class="bg-white p-1.5">
            <img
              :src="`data:image/png;base64,${pageItem.image_base64}`"
              :alt="`Trang ${pageItem.page} của hợp đồng`"
              class="block h-auto w-full select-none"
              loading="lazy"
            />
          </div>
        </article>
      </div>

      <!-- Hiển thị tài liệu DOCX -->
      <div v-else-if="fileType === 'docx' && pages.length > 0" ref="docxContainerRef">
        <div
          class="docx-paper mx-auto overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm transition-all"
          :style="{
            fontSize: `${(zoomPercent / 100) * 0.95}rem`,
            maxWidth: '860px',
          }"
          v-html="pages[0].html"
        />
      </div>

      <!-- Trường hợp trống -->
      <div v-else class="flex min-h-[320px] items-center justify-center text-sm text-slate-500">
        Chưa có nội dung bản chiếu để hiển thị.
      </div>
    </div>
  </section>
</template>
