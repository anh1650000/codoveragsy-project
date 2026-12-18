<script setup>
import { computed } from 'vue'
import {
  CheckCircle2,
  AlertTriangle,
  AlertOctagon,
  Info,
  FileText,
  Clock,
  RotateCcw,
  Upload,
} from 'lucide-vue-next'
import { formatOverallResult, formatTimestamp } from '../utils/formatters'

const props = defineProps({
  contractId: {
    type: [Number, String],
    required: true,
  },
  fileName: {
    type: String,
    default: '',
  },
  overallResult: {
    type: String,
    default: null,
  },
  fields: {
    type: Array,
    default: () => [],
  },
  auditItems: {
    type: Array,
    default: () => [],
  },
  retryCount: {
    type: Number,
    default: 0,
  },
  completedAt: {
    type: String,
    default: null,
  },
  reprocessing: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['reprocess', 'new-audit'])

const verdictMeta = computed(() => formatOverallResult(props.overallResult))

const verifiedStats = computed(() => {
  const total = props.fields.length
  const verified = props.fields.filter((f) => f?.status === 'VERIFIED').length
  const present = props.fields.filter((f) => f?.status !== 'NOT_PRESENT').length
  return { total, verified, present }
})

const bannerTheme = computed(() => {
  const tone = verdictMeta.value.tone
  if (tone === 'success') {
    return {
      wrapper: 'border-emerald-200 bg-emerald-50/75',
      bar: 'bg-emerald-600',
      iconWrap: 'bg-emerald-100 text-emerald-700 ring-emerald-200',
      title: 'text-emerald-950',
      desc: 'text-emerald-900/80',
      pill: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    }
  }
  if (tone === 'warning') {
    return {
      wrapper: 'border-amber-200 bg-amber-50/80',
      bar: 'bg-amber-500',
      iconWrap: 'bg-amber-100 text-amber-700 ring-amber-200',
      title: 'text-amber-950',
      desc: 'text-amber-900/80',
      pill: 'bg-amber-100 text-amber-900 border-amber-200',
    }
  }
  if (tone === 'danger') {
    return {
      wrapper: 'border-red-200 bg-red-50/80',
      bar: 'bg-red-600',
      iconWrap: 'bg-red-100 text-red-700 ring-red-200',
      title: 'text-red-950',
      desc: 'text-red-900/80',
      pill: 'bg-red-100 text-red-800 border-red-200',
    }
  }
  return {
    wrapper: 'border-slate-200 bg-white',
    bar: 'bg-navy-700',
    iconWrap: 'bg-slate-100 text-slate-700 ring-slate-200',
    title: 'text-slate-900',
    desc: 'text-slate-600',
    pill: 'bg-slate-100 text-slate-700 border-slate-200',
  }
})
</script>

<template>
  <section class="mb-5 overflow-hidden rounded-2xl border bg-white shadow-xs" :class="bannerTheme.wrapper">
    <div class="flex flex-col lg:flex-row">
      <!-- Dải màu nhấn kết luận bên trái -->
      <div class="h-1.5 w-full shrink-0 lg:h-auto lg:w-1.5" :class="bannerTheme.bar" />

      <div class="flex flex-1 flex-col justify-between gap-5 p-4 sm:p-5 xl:flex-row xl:items-center">
        <!-- Kết luận tổng thể & thông tin tệp -->
        <div class="flex items-start gap-3.5">
          <div
            class="mt-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ring-1"
            :class="bannerTheme.iconWrap"
          >
            <CheckCircle2 v-if="verdictMeta.tone === 'success'" class="h-6 w-6" :stroke-width="2" />
            <AlertTriangle v-else-if="verdictMeta.tone === 'warning'" class="h-6 w-6" :stroke-width="2" />
            <AlertOctagon v-else-if="verdictMeta.tone === 'danger'" class="h-6 w-6" :stroke-width="2" />
            <Info v-else class="h-6 w-6" :stroke-width="2" />
          </div>

          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <span
                class="inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold"
                :class="bannerTheme.pill"
              >
                Kết luận thẩm định
              </span>
              <span class="inline-flex items-center gap-1 text-xs font-medium text-slate-600">
                <FileText class="h-3.5 w-3.5 text-slate-400" />
                <span class="max-w-[260px] truncate sm:max-w-md">{{ fileName || `Hồ sơ #${contractId}` }}</span>
              </span>
              <span v-if="completedAt" class="inline-flex items-center gap-1 text-xs text-slate-500">
                <Clock class="h-3.5 w-3.5 text-slate-400" />
                {{ formatTimestamp(completedAt) }}
              </span>
            </div>

            <h2 class="mt-1.5 text-lg font-bold tracking-tight sm:text-xl" :class="bannerTheme.title">
              {{ verdictMeta.label }}
            </h2>
            <p class="mt-1 max-w-2xl text-xs leading-relaxed sm:text-sm" :class="bannerTheme.desc">
              {{ verdictMeta.description }}
            </p>
          </div>
        </div>

        <!-- Cụm 4 chỉ số KPI + nút hành động -->
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center xl:shrink-0">
          <div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div class="rounded-xl border border-slate-200/90 bg-white/95 px-3 py-2 shadow-2xs">
              <p class="text-[11px] font-medium text-slate-500">Mã hồ sơ</p>
              <p class="mt-0.5 font-mono text-base font-bold text-slate-900 tabular-nums">#{{ contractId }}</p>
            </div>
            <div class="rounded-xl border border-slate-200/90 bg-white/95 px-3 py-2 shadow-2xs">
              <p class="text-[11px] font-medium text-slate-500">Đã xác minh</p>
              <p class="mt-0.5 font-mono text-base font-bold text-emerald-700 tabular-nums">
                {{ verifiedStats.verified }}/{{ verifiedStats.total }}
              </p>
            </div>
            <div class="rounded-xl border border-slate-200/90 bg-white/95 px-3 py-2 shadow-2xs">
              <p class="text-[11px] font-medium text-slate-500">Cảnh báo</p>
              <p
                class="mt-0.5 font-mono text-base font-bold tabular-nums"
                :class="auditItems.length > 0 ? 'text-red-700' : 'text-emerald-700'"
              >
                {{ auditItems.length }}
              </p>
            </div>
            <div class="rounded-xl border border-slate-200/90 bg-white/95 px-3 py-2 shadow-2xs">
              <p class="text-[11px] font-medium text-slate-500">Lượt hỏi lại</p>
              <p class="mt-0.5 font-mono text-base font-bold text-slate-900 tabular-nums">{{ retryCount }}</p>
            </div>
          </div>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-2xs transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 sm:flex-none"
              :disabled="reprocessing"
              title="Chạy lại quy trình thẩm định trên chính tệp hợp đồng này"
              @click="emit('reprocess')"
            >
              <RotateCcw class="h-3.5 w-3.5" :class="{ 'animate-spin': reprocessing }" />
              <span>Thẩm định lại</span>
            </button>
            <button
              type="button"
              class="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-navy-800 px-3.5 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-navy-700 sm:flex-none"
              @click="emit('new-audit')"
            >
              <Upload class="h-3.5 w-3.5" />
              <span>Tải tệp khác</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
