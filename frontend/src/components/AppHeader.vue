<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import {
  ShieldCheck,
  History,
  Plus,
  Search,
  RefreshCw,
  FileText,
  X,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  Clock,
} from 'lucide-vue-next'
import { formatOverallResult, formatTimestamp } from '../utils/formatters'

const props = defineProps({
  apiHealthy: {
    type: Boolean,
    default: null,
  },
  checkingHealth: {
    type: Boolean,
    default: false,
  },
  hasActiveContract: {
    type: Boolean,
    default: false,
  },
  recentContracts: {
    type: Array,
    default: () => [],
  },
  activeContractId: {
    type: [Number, String],
    default: null,
  },
})

const emit = defineEmits(['check-health', 'new-audit', 'open-contract', 'remove-recent'])

const historyOpen = ref(false)
const lookupInput = ref('')
const lookupError = ref('')
const popoverRef = ref(null)

function toggleHistory() {
  historyOpen.value = !historyOpen.value
  lookupError.value = ''
}

function handleLookupSubmit() {
  const cleaned = String(lookupInput.value || '').trim().replace(/^#/, '')
  const parsedId = Number(cleaned)
  if (!Number.isInteger(parsedId) || parsedId <= 0) {
    lookupError.value = 'Vui lòng nhập mã hồ sơ hợp lệ (số nguyên dương).'
    return
  }
  lookupError.value = ''
  lookupInput.value = ''
  historyOpen.value = false
  emit('open-contract', { contractId: parsedId, fileName: `Hồ sơ #${parsedId}` })
}

function selectRecent(item) {
  historyOpen.value = false
  emit('open-contract', { contractId: item.contractId, fileName: item.fileName })
}

function handleOutsideClick(event) {
  if (!historyOpen.value) return
  if (popoverRef.value && !popoverRef.value.contains(event.target)) {
    historyOpen.value = false
  }
}

function badgeClasses(overallResult) {
  const tone = formatOverallResult(overallResult).tone
  if (tone === 'success') return 'bg-emerald-50 text-emerald-800 border-emerald-200'
  if (tone === 'warning') return 'bg-amber-50 text-amber-800 border-amber-200'
  if (tone === 'danger') return 'bg-red-50 text-red-800 border-red-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}

onMounted(() => {
  document.addEventListener('mousedown', handleOutsideClick)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleOutsideClick)
})
</script>

<template>
  <header class="sticky top-0 z-30 border-b border-slate-200/90 bg-white/95 backdrop-blur-sm">
    <div class="mx-auto flex max-w-[1520px] items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-8">
      <!-- Thương hiệu & tiêu đề nghiệp vụ -->
      <button
        type="button"
        class="group flex items-center gap-3 text-left transition-opacity hover:opacity-90"
        @click="emit('new-audit')"
      >
        <div
          class="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-navy-800 text-white shadow-sm ring-1 ring-navy-900/10"
        >
          <ShieldCheck class="h-5 w-5" :stroke-width="2" />
        </div>
        <div class="min-w-0">
          <h1 class="truncate text-base font-bold tracking-tight text-slate-900 sm:text-lg">
            Hệ thống Thẩm định Hợp đồng
          </h1>
          <p class="hidden truncate text-xs text-slate-500 sm:block">
            Trích xuất kèm kiểm chứng trích dẫn nguồn &amp; đối soát tự động
          </p>
        </div>
      </button>

      <!-- Cụm trạng thái máy chủ và thao tác nhanh -->
      <div class="flex items-center gap-2 sm:gap-3">
        <!-- Trạng thái API -->
        <button
          type="button"
          class="inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors"
          :class="
            apiHealthy === true
              ? 'border-emerald-200 bg-emerald-50/80 text-emerald-800 hover:bg-emerald-100/80'
              : apiHealthy === false
                ? 'border-red-200 bg-red-50 text-red-800 hover:bg-red-100'
                : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
          "
          :title="apiHealthy ? 'Nhấn để kiểm tra lại kết nối máy chủ' : 'Kiểm tra kết nối máy chủ thẩm định'"
          @click="emit('check-health')"
        >
          <span
            class="h-2 w-2 rounded-full"
            :class="
              apiHealthy === true
                ? 'bg-emerald-500'
                : apiHealthy === false
                  ? 'bg-red-500'
                  : 'bg-slate-400'
            "
          />
          <span class="hidden md:inline">
            {{
              apiHealthy === true
                ? 'Máy chủ sẵn sàng'
                : apiHealthy === false
                  ? 'Mất kết nối máy chủ'
                  : 'Đang kiểm tra...'
            }}
          </span>
          <RefreshCw class="h-3.5 w-3.5 opacity-70" :class="{ 'animate-spin': checkingHealth }" />
        </button>

        <!-- Tra cứu / Hồ sơ gần đây -->
        <div ref="popoverRef" class="relative">
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-2xs transition-colors hover:border-slate-300 hover:bg-slate-50 sm:text-sm"
            @click="toggleHistory"
          >
            <History class="h-4 w-4 text-slate-500" />
            <span class="hidden sm:inline">Tra cứu hồ sơ</span>
            <span
              v-if="recentContracts.length > 0"
              class="rounded-full bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-700 tabular-nums"
            >
              {{ recentContracts.length }}
            </span>
          </button>

          <!-- Popover tra cứu nhanh -->
          <div
            v-if="historyOpen"
            class="absolute right-0 mt-2 w-80 origin-top-right rounded-xl border border-slate-200 bg-white p-4 shadow-xl ring-1 ring-slate-900/5 sm:w-96"
          >
            <div class="mb-3 flex items-center justify-between">
              <h2 class="text-sm font-semibold text-slate-900">Mở lại hồ sơ đã thẩm định</h2>
              <button
                type="button"
                class="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                aria-label="Đóng"
                @click="historyOpen = false"
              >
                <X class="h-4 w-4" />
              </button>
            </div>

            <!-- Nhập mã hồ sơ trực tiếp -->
            <form class="mb-4" @submit.prevent="handleLookupSubmit">
              <label for="contract-lookup-input" class="mb-1.5 block text-xs font-medium text-slate-600">
                Nhập mã hồ sơ có sẵn trên máy chủ
              </label>
              <div class="flex gap-2">
                <div class="relative flex-1">
                  <Search
                    class="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-slate-400"
                  />
                  <input
                    id="contract-lookup-input"
                    v-model="lookupInput"
                    type="text"
                    inputmode="numeric"
                    placeholder="Ví dụ: 12"
                    class="w-full rounded-lg border border-slate-300 bg-white py-2 pr-3 pl-8 text-sm text-slate-900 placeholder:text-slate-400 focus:border-navy-600 focus:ring-2 focus:ring-navy-600/20 focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  class="rounded-lg bg-navy-800 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-navy-700"
                >
                  Mở
                </button>
              </div>
              <p v-if="lookupError" class="mt-1.5 text-xs text-red-600">{{ lookupError }}</p>
            </form>

            <!-- Danh sách hồ sơ gần đây trên trình duyệt -->
            <div class="border-t border-slate-100 pt-3">
              <p class="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                Gần đây trên trình duyệt này
              </p>
              <div v-if="recentContracts.length === 0" class="rounded-lg bg-slate-50 px-3 py-4 text-center">
                <p class="text-xs text-slate-500">Chưa có hồ sơ nào được thẩm định trong phiên gần đây.</p>
              </div>
              <ul v-else class="custom-scrollbar max-h-64 space-y-1.5 overflow-y-auto pr-1">
                <li
                  v-for="item in recentContracts"
                  :key="item.contractId"
                  class="group flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 transition-colors"
                  :class="
                    Number(activeContractId) === Number(item.contractId)
                      ? 'border-navy-200 bg-navy-50/60'
                      : 'border-slate-100 bg-white hover:border-slate-200 hover:bg-slate-50'
                  "
                >
                  <button
                    type="button"
                    class="flex min-w-0 flex-1 items-start gap-2.5 text-left"
                    @click="selectRecent(item)"
                  >
                    <FileText class="mt-0.5 h-4 w-4 shrink-0 text-navy-700" />
                    <div class="min-w-0 flex-1">
                      <div class="flex items-center gap-1.5">
                        <span class="truncate text-xs font-semibold text-slate-800">
                          {{ item.fileName }}
                        </span>
                        <span class="shrink-0 font-mono text-[11px] text-slate-400">
                          #{{ item.contractId }}
                        </span>
                      </div>
                      <div class="mt-1 flex flex-wrap items-center gap-1.5">
                        <span
                          class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold"
                          :class="badgeClasses(item.overallResult)"
                        >
                          <CheckCircle2
                            v-if="item.overallResult === 'CLEAN'"
                            class="h-3 w-3"
                          />
                          <AlertTriangle
                            v-else-if="item.overallResult === 'NEEDS_REVIEW'"
                            class="h-3 w-3"
                          />
                          <AlertCircle
                            v-else-if="item.overallResult === 'DISCREPANCY_FOUND'"
                            class="h-3 w-3"
                          />
                          <Clock v-else class="h-3 w-3" />
                          {{ formatOverallResult(item.overallResult).shortLabel }}
                        </span>
                        <span class="text-[10px] text-slate-400">
                          {{ formatTimestamp(item.updatedAt) }}
                        </span>
                      </div>
                    </div>
                  </button>
                  <button
                    type="button"
                    class="rounded p-1 text-slate-300 opacity-0 transition-opacity group-hover:opacity-100 hover:bg-slate-200/70 hover:text-slate-600"
                    aria-label="Xóa khỏi danh sách gần đây"
                    @click.stop="emit('remove-recent', item.contractId)"
                  >
                    <X class="h-3.5 w-3.5" />
                  </button>
                </li>
              </ul>
            </div>
          </div>
        </div>

        <!-- Nút bắt đầu thẩm định hợp đồng mới -->
        <button
          v-if="hasActiveContract"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-navy-800 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-navy-700 sm:text-sm"
          @click="emit('new-audit')"
        >
          <Plus class="h-4 w-4" />
          <span>Hợp đồng mới</span>
        </button>
      </div>
    </div>
  </header>
</template>
