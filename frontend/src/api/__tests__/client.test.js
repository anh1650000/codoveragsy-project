import { describe, it, expect, vi } from 'vitest'
import {
  ApiClientError,
  checkApiHealth,
  fetchAuditResult,
  fetchContractPreview,
  triggerAuditProcess,
  uploadContractFile,
} from '../client'

function makeJsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  }
}

describe('FastAPI HTTP client', () => {
  it('checks API health properly', async () => {
    const okFetch = vi.fn().mockResolvedValue(makeJsonResponse({ status: 'ok' }, 200))
    expect(await checkApiHealth({ baseUrl: 'http://localhost:8000', fetchImpl: okFetch })).toBe(true)

    const failFetch = vi.fn().mockRejectedValue(new Error('ECONNREFUSED'))
    expect(await checkApiHealth({ baseUrl: 'http://localhost:8000', fetchImpl: failFetch })).toBe(false)
  })

  it('calls upload, process, result, and preview endpoints with exact paths', async () => {
    const mockFetch = vi.fn(async (url, init) => {
      if (url.endsWith('/api/v1/contracts/upload') && init.method === 'POST') {
        return makeJsonResponse({ contract_id: 9, file_name: 'hd.pdf', status: 'UPLOADED' }, 201)
      }
      if (url.endsWith('/api/v1/audit/process/9') && init.method === 'POST') {
        return makeJsonResponse({ contract_id: 9, status: 'PROCESSING' }, 202)
      }
      if (url.endsWith('/api/v1/audit/result/9?include_trace=true')) {
        return makeJsonResponse({ contract_id: 9, status: 'DONE', overall_result: 'CLEAN' }, 200)
      }
      if (url.endsWith('/api/v1/contracts/9/preview?field_name=contract_value')) {
        return makeJsonResponse({ file_type: 'pdf', total_pages: 1, pages: [] }, 200)
      }
      return makeJsonResponse({ detail: 'Not found' }, 404)
    })

    const file = new File(['%PDF-1.4'], 'hd.pdf', { type: 'application/pdf' })
    const uploaded = await uploadContractFile(file, { baseUrl: 'http://api:8000', fetchImpl: mockFetch })
    expect(uploaded.contract_id).toBe(9)

    const proc = await triggerAuditProcess(9, { baseUrl: 'http://api:8000', fetchImpl: mockFetch })
    expect(proc.status).toBe('PROCESSING')

    const result = await fetchAuditResult(9, { includeTrace: true, baseUrl: 'http://api:8000', fetchImpl: mockFetch })
    expect(result.overall_result).toBe('CLEAN')

    const preview = await fetchContractPreview(9, {
      fieldName: 'contract_value',
      baseUrl: 'http://api:8000',
      fetchImpl: mockFetch,
    })
    expect(preview.file_type).toBe('pdf')
  })

  it('surfaces FastAPI detail message on HTTP errors', async () => {
    const failFetch = vi.fn().mockResolvedValue(
      makeJsonResponse({ detail: 'Dịch vụ LLM Ollama không khả dụng.' }, 503),
    )

    await expect(
      triggerAuditProcess(5, { baseUrl: 'http://api:8000', fetchImpl: failFetch }),
    ).rejects.toThrow(ApiClientError)

    await expect(
      triggerAuditProcess(5, { baseUrl: 'http://api:8000', fetchImpl: failFetch }),
    ).rejects.toThrow('Ollama không khả dụng')
  })
})
