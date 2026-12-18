<script setup>
import { computed } from 'vue'
import {
  CheckCircle2,
  Circle,
  Clock,
  FileText,
  RefreshCw,
  AlertTriangle,
  Sparkles,
  ShieldCheck,
  Database,
  Cpu,
} from 'lucide-vue-next'
import {
  buildLiveProgressState,
  formatClockTimer,
  formatElapsed,
} from '../utils/formatters'

const props = defineProps({
  contractId: {
    type: [Number, String],
    required: true,
  },
  fileName: {
    type: String,
    default: '',
  },
  traceLog: {
    type: Array,
    default: () => [],
  },
  elapsedSeconds: {
    type: Number,
    default: 0,
  },
  timedOut: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['retry-poll'])

const progressState = computed(() =>
  buildLiveProgressState(props.traceLog, props.elapsedSeconds),
)

function actorBadgeClass(actorType) {
  if (actorType === 'ai') return 'bg-blue-50 text-blue-800 border-blue-200'
  if (actorType === 'verifier') return 'bg-emerald-50 text-emerald-800 border-emerald-200'
  if (actorType === 'database') return 'bg-indigo-50 text-indigo-800 border-indigo-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}
</script>

<template>
  <section class="mx-auto max-w-4xl py-6 sm:py-8">
    <div class="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      <!-- Phần đầu theo dõi tiến trình -->
      <div class="border-b border-slate-200 bg-slate-50/70 px-6 py-5">
        <div class="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div class="min-w-0">
            <div class="flex items-center gap-2 text-xs font-semibold text-navy-700">
              <span class="pulse-indicator inline-block h-2.5 w-2.5 rounded-full bg-navy-600" />
              <span>Đang thẩm định hợp đồng theo thời gian thực</span>
            </div>
            <h2 class="mt-1.5 truncate text-lg font-bold text-slate-900 sm:text-xl">
              {{ progressState.currentStageTitle }}
            </h2>
            <div class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
              <span class="inline-flex items-center gap-1.5 font-medium text-slate-700">
                <FileText class="h-3.5 w-3.5 text-slate-400" />
                {{ fileName || `Hồ sơ #${contractId}` }}
              </span>
              <span class="font-mono text-slate-400">Hồ sơ #{{ contractId }}</span>
            </div>
          </div>

          <!-- Bộ đếm thời gian & bước hoàn thành -->
          <div class="flex shrink-0 items-center gap-3">
            <div class="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-right shadow-2xs">
              <div class="flex items-center justify-end gap-1.5 text-[11px] font-medium text-slate-500">
                <Clock class="h-3.5 w-3.5" />
                <span>Thời gian xử lý</span>
              </div>
              <p class="mt-0.5 font-mono text-lg font-bold text-navy-900 tabular-nums">
                {{ formatClockTimer(elapsedSeconds) }}
              </p>
            </div>
            <div class="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-right shadow-2xs">
              <div class="text-[11px] font-medium text-slate-500">Tiến độ</div>
              <p class="mt-0.5 font-mono text-lg font-bold text-navy-700 tabular-nums">
                {{ progressState.completedCount }}/{{ progressState.totalCount }}
              </p>
            </div>
          </div>
        </div>

        <!-- Thanh tiến độ mượt -->
        <div class="mt-5">
          <div class="mb-1.5 flex items-center justify-between text-xs">
            <span class="font-medium text-slate-600">
              Hoàn tất {{ progressState.completedCount }} trên {{ progressState.totalCount }} công đoạn
            </span>
            <span class="font-mono font-semibold text-navy-800 tabular-nums">
              {{ progressState.progressPercent }}%
            </span>
          </div>
          <div class="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
            <div
              class="h-full rounded-full bg-navy-700 transition-all duration-500 ease-out"
              :style="{ width: `${progressState.progressPercent}%` }"
            />
          </div>
        </div>
      </div>

      <!-- Thông báo khi hệ thống tự động kích hoạt thử lại có mục tiêu -->
      <div
        v-if="progressState.retryCount > 0"
        class="mx-6 mt-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
      >
        <RefreshCw class="mt-0.5 h-4.5 w-4.5 shrink-0 text-amber-700" />
        <div>
          <p class="font-semibold">
            Tự động kiểm tra lại trích dẫn (Lượt {{ progressState.retryCount }})
          </p>
          <p class="mt-0.5 text-xs text-amber-800">
            {{
              progressState.lastRetrySummary ||
              'Hệ thống phát hiện trường chưa khớp trích dẫn và đang yêu cầu trích xuất lại đúng trường đó.'
            }}
          </p>
        </div>
      </div>

      <!-- Thông báo quá thời gian chờ -->
      <div
        v-if="timedOut"
        class="mx-6 mt-5 flex flex-col items-start justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3.5 sm:flex-row sm:items-center"
      >
        <div class="flex items-start gap-2.5 text-amber-900">
          <AlertTriangle class="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
          <div class="text-xs leading-relaxed">
            <p class="font-semibold text-sm">
              Đã chờ hơn {{ formatElapsed(elapsedSeconds) }} nhưng máy chủ vẫn đang xử lý
            </p>
            <p class="mt-0.5 text-amber-800">
              Quá trình chạy nền vẫn tiếp tục trên máy chủ. Bạn có thể nhấn kiểm tra lại mà không cần tải lại tệp.
            </p>
          </div>
        </div>
        <button
          type="button"
          class="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-700 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-amber-800"
          @click="emit('retry-poll')"
        >
          <RefreshCw class="h-3.5 w-3.5" />
          <span>Kiểm tra lại kết quả</span>
        </button>
      </div>

      <!-- Danh sách 9 công đoạn thực thi trực tiếp -->
      <div class="p-6">
        <ol class="space-y-2.5">
          <li
            v-for="(step, idx) in progressState.steps"
            :key="step.node"
            class="flex items-start justify-between gap-3 rounded-xl border px-4 py-3 transition-all duration-200"
            :class="
              step.status === 'done'
                ? 'border-emerald-200/80 bg-emerald-50/40'
                : step.status === 'active'
                  ? 'border-navy-300 bg-navy-50/60 shadow-2xs ring-1 ring-navy-600/15'
                  : 'border-slate-100 bg-slate-50/40'
            "
          >
            <div class="flex min-w-0 items-start gap-3">
              <!-- Biểu tượng trạng thái -->
              <div class="mt-0.5 shrink-0">
                <CheckCircle2
                  v-if="step.status === 'done'"
                  class="h-5 w-5 text-emerald-600"
                  :stroke-width="2"
                />
                <span
                  v-else-if="step.status === 'active'"
                  class="flex h-5 w-5 items-center justify-center"
                >
                  <span class="pulse-indicator h-3 w-3 rounded-full bg-navy-600 ring-4 ring-navy-100" />
                </span>
                <Circle v-else class="h-5 w-5 text-slate-300" :stroke-width="1.75" />
              </div>

              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span
                    class="text-sm font-semibold"
                    :class="
                      step.status === 'pending'
                        ? 'text-slate-400'
                        : step.status === 'active'
                          ? 'text-navy-900'
                          : 'text-slate-900'
                    "
                  >
                    {{ idx + 1 }}. {{ step.title }}
                  </span>
                  <span
                    class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold"
                    :class="
                      step.status === 'pending'
                        ? 'border-slate-200 bg-white text-slate-400'
                        : actorBadgeClass(step.actorType)
                    "
                  >
                    <Sparkles v-if="step.actorType === 'ai'" class="h-2.5 w-2.5" />
                    <ShieldCheck v-else-if="step.actorType === 'verifier'" class="h-2.5 w-2.5" />
                    <Database v-else-if="step.actorType === 'database'" class="h-2.5 w-2.5" />
                    <Cpu v-else class="h-2.5 w-2.5" />
                    {{ step.actorLabel }}
                  </span>
                </div>
                <p
                  class="mt-0.5 text-xs leading-relaxed"
                  :class="step.status === 'pending' ? 'text-slate-400' : 'text-slate-600'"
                >
                  {{ step.summary }}
                </p>
              </div>
            </div>

            <!-- Nhãn trạng thái bên phải -->
            <div class="shrink-0 text-right">
              <span
                v-if="step.status === 'done'"
                class="inline-block rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800"
              >
                Hoàn tất
              </span>
              <span
                v-else-if="step.status === 'active'"
                class="inline-block rounded-full bg-navy-100 px-2.5 py-0.5 text-[11px] font-semibold text-navy-800"
              >
                Đang chạy...
              </span>
              <span v-else class="text-[11px] font-medium text-slate-400">Chờ</span>
              <p v-if="step.timestamp" class="mt-1 font-mono text-[10px] text-slate-400 tabular-nums">
                {{ step.timestamp }}
              </p>
            </div>
          </li>
        </ol>
      </div>
    </div>
  </section>
</template>
