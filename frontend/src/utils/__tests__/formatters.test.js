import { describe, it, expect } from 'vitest'
import {
  buildEvidenceSegments,
  buildLiveProgressState,
  formatAuditError,
  formatClockTimer,
  formatElapsed,
  formatFieldName,
  formatFieldStatus,
  formatFieldValue,
  formatLocation,
  formatMatchScore,
  formatOverallResult,
  formatTraceTimeline,
  humanizeTechnicalText,
  humanizeTraceDecision,
  sortFieldsByBusinessOrder,
} from '../formatters'
import {
  loadRecentContracts,
  removeRecentContract,
  saveRecentContract,
} from '../sessionHistory'

describe('Vietnamese business formatters (no raw code leaks)', () => {
  it('maps all field names to natural Vietnamese without exposing raw variable names', () => {
    const rawKeys = [
      'party_a_name',
      'party_b_name',
      'party_b_tax_code',
      'party_b_legal_representative',
      'contract_value',
      'effective_date',
      'payment_terms',
    ]
    for (const key of rawKeys) {
      const label = formatFieldName(key)
      expect(label).not.toContain(key)
      expect(label).not.toContain('_')
    }
    expect(formatFieldName('party_b_tax_code')).toBe('Mã số thuế đối tác')
  })

  it('maps overall results, field statuses, and audit errors cleanly', () => {
    const clean = formatOverallResult('CLEAN')
    expect(clean.tone).toBe('success')
    expect(clean.label).not.toContain('CLEAN')

    const discrepancy = formatOverallResult('DISCREPANCY_FOUND')
    expect(discrepancy.tone).toBe('danger')
    expect(discrepancy.label).not.toContain('DISCREPANCY_FOUND')

    const verified = formatFieldStatus('VERIFIED')
    expect(verified.tone).toBe('success')
    expect(verified.label).toBe('Đã xác minh')

    const mismatch = formatFieldStatus('VALUE_NOT_IN_QUOTE')
    expect(mismatch.tone).toBe('danger')
    expect(mismatch.label).not.toContain('VALUE_NOT_IN_QUOTE')

    const overLimit = formatAuditError('VALUE_OVER_LIMIT')
    expect(overLimit.tone).toBe('danger')
    expect(overLimit.label).toBe('Vượt hạn mức phê duyệt')
  })

  it('formats VND currency, match scores, locations, and timers clearly', () => {
    expect(formatFieldValue('2000000000', 'contract_value')).toBe('2.000.000.000 VNĐ')
    expect(formatFieldValue('500 triệu đồng', 'contract_value')).toBe('500 triệu đồng')
    expect(formatFieldValue(null, 'payment_terms')).toBe('Không đề cập')
    expect(formatMatchScore(96.45)).toBe('96.5%')
    expect(formatMatchScore(null)).toBe('—')
    expect(formatLocation(2, 11)).toBe('Trang 2 · Đoạn 11')
    expect(formatLocation(null, 4)).toBe('Đoạn 4')
    expect(formatClockTimer(125)).toBe('02:05')
    expect(formatElapsed(125)).toBe('2 phút 05 giây')
  })

  it('sorts fields in consistent business order', () => {
    const sorted = sortFieldsByBusinessOrder([
      { name: 'payment_terms' },
      { name: 'party_b_tax_code' },
      { name: 'party_a_name' },
    ])
    expect(sorted.map((f) => f.name)).toEqual(['party_a_name', 'party_b_tax_code', 'payment_terms'])
  })
})

describe('Dual-color evidence segmentation', () => {
  it('splits quote and value accurately including digit-formatted numbers', () => {
    const segments = buildEvidenceSegments(
      {
        before: 'Điều 3: ',
        match: 'Tổng giá trị hợp đồng là 500.000.000 đồng.',
        after: ' (đã gồm VAT)',
      },
      '500000000',
    )
    expect(segments.some((s) => s.role === 'plain' && s.text === 'Điều 3: ')).toBe(true)
    expect(segments.some((s) => s.role === 'value' && s.text === '500.000.000')).toBe(true)
    expect(segments.some((s) => s.role === 'quote')).toBe(true)
  })

  it('returns empty list for missing evidence context', () => {
    expect(buildEvidenceSegments(null, 'abc')).toEqual([])
    expect(buildEvidenceSegments({ before: 'x', match: '', after: 'y' })).toEqual([])
  })
})

describe('Live progress & trace humanization', () => {
  it('tracks multi-agent progress and targeted retries cleanly', () => {
    const initial = buildLiveProgressState([], 2)
    expect(initial.completedCount).toBe(0)
    expect(initial.steps[0].status).toBe('active')

    const retryTrace = [
      { node: 'parse_node', ts: '2026-03-01T10:00:01Z', summary: 'Đã tách 20 chunks', decision: 'next' },
      { node: 'route_context_node', ts: '2026-03-01T10:00:02Z', summary: 'Lọc ngữ cảnh', decision: 'next' },
      { node: 'party_extraction_node', ts: '2026-03-01T10:00:05Z', summary: 'Trích xuất các bên', decision: 'next' },
      { node: 'contract_terms_extraction_node', ts: '2026-03-01T10:00:08Z', summary: 'Trích xuất điều khoản', decision: 'next' },
      { node: 'merge_extractions_node', ts: '2026-03-01T10:00:09Z', summary: 'Hợp nhất 7 trường', decision: 'next' },
      { node: 'verify_citation_node', ts: '2026-03-01T10:00:10Z', summary: 'Lỗi contract_value', decision: 'retry' },
      { node: 'targeted_retry_node', ts: '2026-03-01T10:00:13Z', summary: 'Hỏi lại contract_value', decision: 'retry #1' },
    ]
    const state = buildLiveProgressState(retryTrace, 14)
    expect(state.retryCount).toBe(1)
    expect(state.lastRetrySummary).toContain('Giá trị hợp đồng')
    expect(state.lastRetrySummary).not.toContain('contract_value')

    const verifyStep = state.steps.find((s) => s.node === 'verify_citation_node')
    expect(verifyStep.status).toBe('active')

    const timeline = formatTraceTimeline(retryTrace)
    expect(timeline[0].title).toBe('Đọc & phân tách cấu trúc tài liệu')
    expect(timeline[0].summary).toContain('đoạn văn')
    expect(humanizeTraceDecision('next')).toBe('Chuyển bước tiếp theo')
    expect(humanizeTechnicalText('Lỗi party_b_tax_code: IDENTITY_MISMATCH')).toBe(
      'Lỗi Mã số thuế đối tác: Sai lệch thông tin định danh',
    )
  })
})

describe('Recent session history (localStorage)', () => {
  it('saves, deduplicates, and removes recent contracts safely', () => {
    const store = new Map()
    const mockStorage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, v),
    }

    saveRecentContract({ contractId: 1, fileName: 'hd_01.pdf', overallResult: 'CLEAN' }, mockStorage)
    saveRecentContract({ contractId: 2, fileName: 'hd_02.docx', overallResult: 'DISCREPANCY_FOUND' }, mockStorage)
    saveRecentContract({ contractId: 1, fileName: 'hd_01.pdf', overallResult: 'NEEDS_REVIEW' }, mockStorage)

    const loaded = loadRecentContracts(mockStorage)
    expect(loaded).toHaveLength(2)
    expect(loaded[0].contractId).toBe(1)
    expect(loaded[0].overallResult).toBe('NEEDS_REVIEW')

    const afterRemove = removeRecentContract(1, mockStorage)
    expect(afterRemove).toHaveLength(1)
    expect(afterRemove[0].contractId).toBe(2)
  })
})
