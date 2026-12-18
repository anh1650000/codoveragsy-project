/**
 * Các hàm thuần chuyển đổi dữ liệu kỹ thuật từ FastAPI sang ngôn ngữ nghiệp vụ tiếng Việt
 * tự nhiên, sạch tên biến/mã nội bộ để hiển thị trực quan cho người dùng cuối & hội đồng.
 */

export const FIELD_LABELS = {
  party_a_name: 'Bên A (Đơn vị mình)',
  party_b_name: 'Bên B (Đối tác)',
  party_b_tax_code: 'Mã số thuế đối tác',
  party_b_legal_representative: 'Người đại diện pháp luật',
  contract_value: 'Giá trị hợp đồng',
  effective_date: 'Ngày hiệu lực',
  payment_terms: 'Điều khoản thanh toán',
}

export const FIELD_ORDER = [
  'party_a_name',
  'party_b_name',
  'party_b_tax_code',
  'party_b_legal_representative',
  'contract_value',
  'effective_date',
  'payment_terms',
]

export const REQUIRED_FIELDS = new Set([
  'party_b_name',
  'party_b_tax_code',
  'contract_value',
])

export const OVERALL_RESULT_META = {
  CLEAN: {
    label: 'Hợp lệ — Đủ điều kiện thông qua',
    shortLabel: 'Hợp lệ',
    tone: 'success',
    description:
      'Toàn bộ thông tin trọng yếu đã được xác minh trích dẫn trên tài liệu gốc và khớp với hồ sơ đối tác trong hệ thống.',
  },
  NEEDS_REVIEW: {
    label: 'Cần rà soát thủ công',
    shortLabel: 'Cần rà soát',
    tone: 'warning',
    description:
      'Một số thông tin bắt buộc bị thiếu hoặc chưa đạt ngưỡng xác minh trích dẫn tự động. Chuyên viên cần đối chiếu lại trực tiếp.',
  },
  DISCREPANCY_FOUND: {
    label: 'Phát hiện sai lệch cần xử lý',
    shortLabel: 'Có sai lệch',
    tone: 'danger',
    description:
      'Phát hiện thông tin hợp đồng sai khác so với cơ sở dữ liệu đối tác, vượt hạn mức phê duyệt hoặc tồn tại mâu thuẫn giữa các điều khoản.',
  },
}

export const FIELD_STATUS_META = {
  VERIFIED: {
    label: 'Đã xác minh',
    tone: 'success',
    hint: 'Đoạn trích dẫn tồn tại nguyên văn trong hợp đồng và giá trị khớp chính xác với trích dẫn.',
  },
  QUOTE_NOT_FOUND: {
    label: 'Chưa tìm thấy nguồn',
    tone: 'danger',
    hint: 'Hệ thống không tìm thấy đoạn trích dẫn tương ứng trong văn bản gốc.',
  },
  VALUE_NOT_IN_QUOTE: {
    label: 'Giá trị lệch trích dẫn',
    tone: 'danger',
    hint: 'Tìm thấy đoạn văn gốc nhưng giá trị trích xuất không trùng khớp với nội dung trích dẫn.',
  },
  NOT_PRESENT: {
    label: 'Không đề cập',
    tone: 'neutral',
    hint: 'Tài liệu hợp đồng không chứa thông tin cho trường này.',
  },
}

export const AUDIT_ERROR_META = {
  ENTITY_NOT_FOUND: {
    label: 'Đối tác chưa có trong hệ thống',
    category: 'Đối soát đối tác',
    tone: 'danger',
  },
  IDENTITY_MISMATCH: {
    label: 'Sai lệch thông tin định danh',
    category: 'Đối soát đối tác',
    tone: 'danger',
  },
  VALUE_OVER_LIMIT: {
    label: 'Vượt hạn mức phê duyệt',
    category: 'Kiểm soát hạn mức',
    tone: 'danger',
  },
  NEEDS_HUMAN_REVIEW: {
    label: 'Cần chuyên viên kiểm tra',
    category: 'Xác minh trích dẫn',
    tone: 'warning',
  },
  INTERNAL_CONFLICT: {
    label: 'Mâu thuẫn giữa các điều khoản',
    category: 'Tính nhất quán tài liệu',
    tone: 'warning',
  },
}

// Danh sách công đoạn chuẩn của hệ thống thẩm định theo thứ tự thực thi
export const PIPELINE_STAGES = [
  {
    node: 'parse_node',
    title: 'Đọc & phân tách cấu trúc tài liệu',
    description: 'Tách đoạn văn bản, bảng biểu PDF/DOCX và loại bỏ tiêu đề lặp lại',
    actorType: 'system',
    actorLabel: 'Phân tích tài liệu',
  },
  {
    node: 'route_context_node',
    title: 'Chọn lọc ngữ cảnh trọng yếu',
    description: 'Lọc đúng các đoạn chứa thông tin các bên và điều khoản cần thẩm định',
    actorType: 'system',
    actorLabel: 'Định tuyến ngữ cảnh',
  },
  {
    node: 'party_extraction_node',
    title: 'Trích xuất thông tin các bên',
    description: 'Đọc Tên Bên A/B, Mã số thuế và Người đại diện kèm đoạn trích dẫn gốc',
    actorType: 'ai',
    actorLabel: 'Tác vụ AI #1',
  },
  {
    node: 'contract_terms_extraction_node',
    title: 'Trích xuất điều khoản chính',
    description: 'Đọc Giá trị hợp đồng, Ngày hiệu lực và Điều khoản thanh toán',
    actorType: 'ai',
    actorLabel: 'Tác vụ AI #2',
  },
  {
    node: 'merge_extractions_node',
    title: 'Hợp nhất kết quả trích xuất',
    description: 'Tổng hợp kết quả từ hai tác vụ chuyên biệt và kiểm tra phạm vi dữ liệu',
    actorType: 'system',
    actorLabel: 'Kiểm soát mã thuần',
  },
  {
    node: 'verify_citation_node',
    title: 'Kiểm chứng trích dẫn 2 lớp',
    description: 'Đối chiếu nguyên văn đoạn trích dẫn và giá trị bằng thuật toán thuần',
    actorType: 'verifier',
    actorLabel: 'Kiểm chứng mã thuần',
  },
  {
    node: 'detect_conflicts_node',
    title: 'Quét mâu thuẫn giữa các điều khoản',
    description: 'Kiểm tra chéo toàn văn bản để phát hiện giá trị tự mâu thuẫn nội tại',
    actorType: 'verifier',
    actorLabel: 'Kiểm chứng mã thuần',
  },
  {
    node: 'reconcile_db_node',
    title: 'Đối soát cơ sở dữ liệu đối tác',
    description: 'So khớp tên đối tác, mã số thuế, người đại diện và hạn mức hợp đồng',
    actorType: 'database',
    actorLabel: 'Đối soát hệ thống',
  },
  {
    node: 'generate_report_node',
    title: 'Tổng hợp báo cáo thẩm định',
    description: 'Hoàn thiện cảnh báo, kết luận tổng thể và lưu kết quả hồ sơ',
    actorType: 'system',
    actorLabel: 'Tổng hợp báo cáo',
  },
]

const EXTRA_STAGE_META = {
  extract_node: {
    node: 'extract_node',
    title: 'Trích xuất thông tin hợp đồng',
    description: 'Trích xuất toàn bộ 7 trường thông tin kèm trích dẫn nguyên văn',
    actorType: 'ai',
    actorLabel: 'Tác vụ AI',
  },
  targeted_retry_node: {
    node: 'targeted_retry_node',
    title: 'Yêu cầu trích xuất lại trường chưa khớp',
    description: 'Chỉ hỏi lại tác vụ phụ trách đúng các trường không vượt qua kiểm chứng',
    actorType: 'ai',
    actorLabel: 'Thử lại có mục tiêu',
  },
  retry_extraction_node: {
    node: 'retry_extraction_node',
    title: 'Yêu cầu trích xuất lại trường chưa khớp',
    description: 'Yêu cầu trích xuất lại các trường chưa khớp trích dẫn nguồn',
    actorType: 'ai',
    actorLabel: 'Thử lại có mục tiêu',
  },
}

const STAGE_META_MAP = Object.fromEntries([
  ...PIPELINE_STAGES.map((stage) => [stage.node, stage]),
  ...Object.entries(EXTRA_STAGE_META),
])

export function formatFieldName(name) {
  if (!name) return 'Thông tin chung'
  return FIELD_LABELS[name] || 'Trường thông tin khác'
}

export function isRequiredField(name) {
  return REQUIRED_FIELDS.has(name)
}

export function sortFieldsByBusinessOrder(fields) {
  if (!Array.isArray(fields)) return []
  return [...fields].sort((a, b) => {
    const idxA = FIELD_ORDER.indexOf(a?.name)
    const idxB = FIELD_ORDER.indexOf(b?.name)
    const orderA = idxA === -1 ? 999 : idxA
    const orderB = idxB === -1 ? 999 : idxB
    return orderA - orderB
  })
}

export function formatOverallResult(overallResult) {
  if (!overallResult) {
    return {
      label: 'Đang chờ kết luận',
      shortLabel: 'Chưa có kết quả',
      tone: 'neutral',
      description: 'Hệ thống chưa ghi nhận kết luận thẩm định cho hồ sơ này.',
    }
  }
  return (
    OVERALL_RESULT_META[overallResult] || {
      label: 'Đã hoàn tất xử lý',
      shortLabel: 'Hoàn tất',
      tone: 'neutral',
      description: 'Kết luận thẩm định đã được trả về từ máy chủ.',
    }
  )
}

export function formatFieldStatus(status) {
  if (!status) {
    return {
      label: 'Chưa xác định',
      tone: 'neutral',
      hint: 'Chưa có trạng thái kiểm chứng.',
    }
  }
  return (
    FIELD_STATUS_META[status] || {
      label: 'Chưa xác định',
      tone: 'neutral',
      hint: 'Trạng thái kiểm chứng từ hệ thống.',
    }
  )
}

export function formatAuditError(errorType) {
  return (
    AUDIT_ERROR_META[errorType] || {
      label: 'Cảnh báo cần lưu ý',
      category: 'Kiểm tra chung',
      tone: 'warning',
    }
  )
}

export function formatCurrencyIfPureDigits(value) {
  if (value === null || value === undefined) return null
  const str = String(value).trim()
  if (!/^\d{5,}$/.test(str)) return null
  const num = Number(str)
  if (!Number.isFinite(num)) return null
  return `${new Intl.NumberFormat('vi-VN').format(num)} VNĐ`
}

export function formatFieldValue(value, fieldName = null) {
  if (value === null || value === undefined) return 'Không đề cập'
  const text = String(value).trim()
  if (!text) return 'Không đề cập'

  if (fieldName === 'contract_value') {
    const formattedVnd = formatCurrencyIfPureDigits(text)
    if (formattedVnd) return formattedVnd
  }
  return text
}

export function formatMatchScore(score) {
  if (score === null || score === undefined || Number.isNaN(Number(score))) {
    return '—'
  }
  return `${Number(score).toFixed(1)}%`
}

export function formatLocation(page, chunkId) {
  const parts = []
  if (page !== null && page !== undefined) {
    parts.push(`Trang ${page}`)
  }
  if (chunkId !== null && chunkId !== undefined) {
    parts.push(`Đoạn ${chunkId}`)
  }
  return parts.length ? parts.join(' · ') : 'Chưa định vị'
}

export function formatElapsed(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const minutes = Math.floor(total / 60)
  const rem = total % 60
  if (minutes === 0) {
    return `${rem} giây`
  }
  return `${minutes} phút ${String(rem).padStart(2, '0')} giây`
}

export function formatClockTimer(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const minutes = Math.floor(total / 60)
  const rem = total % 60
  return `${String(minutes).padStart(2, '0')}:${String(rem).padStart(2, '0')}`
}

export function formatTimestamp(isoString) {
  if (!isoString) return '—'
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) return '—'
  return new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  }).format(parsed)
}

export function formatTimeOnly(isoString) {
  if (!isoString) return ''
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) return ''
  return new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(parsed)
}

export function formatFileSize(bytes) {
  const size = Number(bytes) || 0
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

/**
 * Dịch các mã kỹ thuật còn sót trong chuỗi tóm tắt hoặc quyết định từ backend
 * sang câu tiếng Việt tự nhiên cho người dùng cuối.
 */
export function humanizeTechnicalText(rawText) {
  if (!rawText) return ''
  let text = String(rawText).trim()
  if (!text) return ''

  // Thay tên trường kỹ thuật thành tên nghiệp vụ tiếng Việt
  for (const [key, label] of Object.entries(FIELD_LABELS)) {
    text = text.replaceAll(key, label)
  }

  // Thay mã trạng thái / mã lỗi kỹ thuật nếu xuất hiện trong câu giải thích
  const codeReplacements = [
    ['DISCREPANCY_FOUND', 'Có sai lệch'],
    ['NEEDS_HUMAN_REVIEW', 'Cần chuyên viên kiểm tra'],
    ['NEEDS_REVIEW', 'Cần rà soát thủ công'],
    ['ENTITY_NOT_FOUND', 'Đối tác chưa có trong hệ thống'],
    ['IDENTITY_MISMATCH', 'Sai lệch thông tin định danh'],
    ['VALUE_OVER_LIMIT', 'Vượt hạn mức phê duyệt'],
    ['INTERNAL_CONFLICT', 'Mâu thuẫn giữa các điều khoản'],
    ['QUOTE_NOT_FOUND', 'Chưa tìm thấy nguồn'],
    ['VALUE_NOT_IN_QUOTE', 'Giá trị lệch trích dẫn'],
    ['NOT_PRESENT', 'Không đề cập'],
    ['VERIFIED', 'Đã xác minh'],
    ['CLEAN', 'Hợp lệ'],
    ['party_extraction_agent', 'Tác vụ trích xuất các bên'],
    ['contract_terms_extraction_agent', 'Tác vụ trích xuất điều khoản'],
    ['chunks', 'đoạn văn'],
    ['chunk', 'đoạn văn'],
  ]
  for (const [code, vi] of codeReplacements) {
    text = text.replaceAll(code, vi)
  }

  return text
}

export function humanizeTraceDecision(decision) {
  if (!decision) return ''
  const raw = String(decision).trim()
  const lower = raw.toLowerCase()

  if (lower === 'next' || lower === 'continue' || lower === 'ok' || lower === 'proceed') {
    return 'Chuyển bước tiếp theo'
  }
  if (lower === 'reconcile' || lower === 'reconcile_db_node' || lower === 'detect_conflicts_node') {
    return 'Đạt kiểm chứng — chuyển đối soát'
  }
  if (lower === 'done' || lower === 'complete' || lower === 'end') {
    return 'Hoàn tất quy trình'
  }
  if (lower.startsWith('retry')) {
    return humanizeTechnicalText(raw.replace(/^retry/i, 'Yêu cầu trích xuất lại'))
  }
  if (lower.startsWith('skip')) {
    return 'Bỏ qua theo cấu hình'
  }
  return humanizeTechnicalText(raw)
}

export function getStageMeta(nodeName) {
  return (
    STAGE_META_MAP[nodeName] || {
      node: nodeName || 'unknown',
      title: 'Bước xử lý hệ thống',
      description: 'Thực hiện công đoạn thẩm định dữ liệu hợp đồng',
      actorType: 'system',
      actorLabel: 'Hệ thống',
    }
  )
}

/**
 * Tính trạng thái từng công đoạn và phần trăm tiến độ theo trace_log thời gian thực.
 */
export function buildLiveProgressState(traceLog, elapsedSeconds = 0) {
  const entries = Array.isArray(traceLog) ? traceLog : []
  const latestByNode = {}
  let usesSingleAgent = false
  const retryEntries = []

  for (const entry of entries) {
    const node = String(entry?.node || '')
    if (!node) continue
    latestByNode[node] = entry
    if (node === 'extract_node') usesSingleAgent = true
    if (node === 'targeted_retry_node' || node === 'retry_extraction_node') {
      retryEntries.push(entry)
    }
  }

  const orderedStages = usesSingleAgent
    ? [PIPELINE_STAGES[0], EXTRA_STAGE_META.extract_node, ...PIPELINE_STAGES.slice(5)]
    : [...PIPELINE_STAGES]

  const stageKeys = orderedStages.map((s) => s.node)
  let lastDoneIdx = -1
  stageKeys.forEach((key, idx) => {
    if (latestByNode[key]) lastDoneIdx = idx
  })

  const lastNode = entries.length ? String(entries[entries.length - 1]?.node || '') : ''
  let activeIdx
  if (lastNode === 'targeted_retry_node' || lastNode === 'retry_extraction_node') {
    const verifyIdx = stageKeys.indexOf('verify_citation_node')
    activeIdx = verifyIdx !== -1 ? verifyIdx : Math.min(lastDoneIdx + 1, orderedStages.length - 1)
  } else if (lastDoneIdx >= orderedStages.length - 1) {
    activeIdx = -1
  } else {
    activeIdx = lastDoneIdx + 1
  }

  let completedCount = 0
  const steps = orderedStages.map((stage, idx) => {
    if (idx <= lastDoneIdx && idx !== activeIdx) {
      completedCount += 1
      const summary = humanizeTechnicalText(latestByNode[stage.node]?.summary) || stage.description
      return {
        ...stage,
        status: 'done',
        summary,
        timestamp: formatTimeOnly(latestByNode[stage.node]?.ts),
      }
    }
    if (idx === activeIdx) {
      return {
        ...stage,
        status: 'active',
        summary: stage.description,
        timestamp: '',
      }
    }
    return {
      ...stage,
      status: 'pending',
      summary: stage.description,
      timestamp: '',
    }
  })

  const totalCount = Math.max(orderedStages.length, 1)
  let progress
  let currentStageTitle
  if (lastDoneIdx >= orderedStages.length - 1 && activeIdx === -1) {
    progress = 1
    currentStageTitle = 'Hoàn tất thẩm định hợp đồng'
  } else {
    const baseRatio = completedCount / totalCount
    const smoothHint = Math.min(0.07, ((Number(elapsedSeconds) || 0) % 12) / 170)
    progress = Math.min(0.96, Math.max(0.05, baseRatio + smoothHint))
    currentStageTitle =
      activeIdx >= 0 && activeIdx < totalCount ? orderedStages[activeIdx].title : orderedStages[0].title
  }

  const lastRetry = retryEntries.length ? retryEntries[retryEntries.length - 1] : null
  return {
    progress,
    progressPercent: Math.round(progress * 100),
    currentStageTitle,
    completedCount,
    totalCount,
    retryCount: retryEntries.length,
    lastRetrySummary: lastRetry ? humanizeTechnicalText(lastRetry.summary) : '',
    steps,
  }
}

/**
 * Tìm vị trí [start, end) của giá trị trích xuất bên trong đoạn trích dẫn gốc
 * để tô sáng 2 lớp (Quote vàng / Value xanh) mà không cần dùng v-html.
 */
export function findValueSpanInText(text, value) {
  if (!text || !value) return null
  const valClean = String(value).trim()
  if (!valClean) return null

  const directIdx = text.toLowerCase().indexOf(valClean.toLowerCase())
  if (directIdx !== -1) {
    return [directIdx, directIdx + valClean.length]
  }

  // Hỗ trợ chuỗi chữ số có dấu ngăn cách khác nhau (vd "500000000" trong "500.000.000")
  const valDigits = valClean.replace(/\D/g, '')
  if (valDigits.length >= 4) {
    const digitIndices = []
    let textDigits = ''
    for (let i = 0; i < text.length; i += 1) {
      if (/\d/.test(text[i])) {
        digitIndices.push(i)
        textDigits += text[i]
      }
    }
    const digitPos = textDigits.indexOf(valDigits)
    if (digitPos !== -1) {
      return [digitIndices[digitPos], digitIndices[digitPos + valDigits.length - 1] + 1]
    }
  }
  return null
}

export function buildEvidenceSegments(evidenceContext, value = null) {
  if (!evidenceContext || typeof evidenceContext !== 'object') return []
  const before = String(evidenceContext.before || '')
  const match = String(evidenceContext.match || '')
  const after = String(evidenceContext.after || '')
  if (!match) return []

  const segments = []
  if (before) segments.push({ text: before, role: 'plain' })

  const span = findValueSpanInText(match, value)
  if (!span) {
    segments.push({ text: match, role: 'quote' })
  } else {
    const [start, end] = span
    if (start > 0) segments.push({ text: match.slice(0, start), role: 'quote' })
    segments.push({ text: match.slice(start, end), role: 'value' })
    if (end < match.length) segments.push({ text: match.slice(end), role: 'quote' })
  }

  if (after) segments.push({ text: after, role: 'plain' })
  return segments
}

export function formatTraceTimeline(traceLog) {
  if (!Array.isArray(traceLog)) return []
  return traceLog.map((entry, idx) => {
    const meta = getStageMeta(entry?.node)
    return {
      id: `${idx}-${entry?.node || 'step'}`,
      stepNumber: idx + 1,
      node: entry?.node || '',
      title: meta.title,
      actorType: meta.actorType,
      actorLabel: meta.actorLabel,
      time: formatTimeOnly(entry?.ts),
      summary: humanizeTechnicalText(entry?.summary) || meta.description,
      decision: humanizeTraceDecision(entry?.decision),
    }
  })
}
