/**
 * Client HTTP mỏng giao tiếp với các endpoint FastAPI hiện có.
 * Khi chạy dev qua Vite hoặc qua Nginx trong Docker, mặc định dùng đường dẫn tương đối ('')
 * để tận dụng reverse proxy và tránh lỗi CORS. Có thể ghi đè qua VITE_API_BASE_URL.
 */

export class ApiClientError extends Error {
  constructor(message, statusCode = null) {
    super(message)
    this.name = 'ApiClientError'
    this.statusCode = statusCode
  }
}

export function getApiBaseUrl() {
  const raw = (import.meta.env?.VITE_API_BASE_URL || '').trim()
  return raw ? raw.replace(/\/+$/, '') : ''
}

export function getPollConfig() {
  const rawInterval = Number(import.meta.env?.VITE_POLL_INTERVAL_MS)
  const rawTimeout = Number(import.meta.env?.VITE_POLL_TIMEOUT_MS)
  return {
    intervalMs: Number.isFinite(rawInterval) && rawInterval >= 500 ? rawInterval : 1200,
    timeoutMs: Number.isFinite(rawTimeout) && rawTimeout >= 5000 ? rawTimeout : 600000,
  }
}

function buildUrl(path, baseUrl = getApiBaseUrl()) {
  const cleanBase = (baseUrl || '').replace(/\/+$/, '')
  const cleanPath = path.startsWith('/') ? path : `/${path}`
  return `${cleanBase}${cleanPath}`
}

async function extractErrorDetail(response) {
  try {
    const data = await response.json()
    if (data && typeof data === 'object' && data.detail) {
      return String(data.detail)
    }
  } catch {
    // Phản hồi không phải JSON hợp lệ -> đọc dạng văn bản thuần
  }
  try {
    const text = (await response.text()).trim()
    if (text) return text
  } catch {
    // Bỏ qua lỗi đọc body dự phòng
  }
  return `Lỗi máy chủ (mã ${response.status})`
}

export async function checkApiHealth({ baseUrl, fetchImpl = fetch } = {}) {
  const url = buildUrl('/api/v1/healthz', baseUrl)
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 4500)
  try {
    const response = await fetchImpl(url, {
      method: 'GET',
      signal: controller.signal,
    })
    return response.ok
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

export async function uploadContractFile(file, { baseUrl, fetchImpl = fetch } = {}) {
  const url = buildUrl('/api/v1/contracts/upload', baseUrl)
  const formData = new FormData()
  formData.append('file', file, file.name)

  let response
  try {
    response = await fetchImpl(url, {
      method: 'POST',
      body: formData,
    })
  } catch {
    throw new ApiClientError('Không thể kết nối tới máy chủ thẩm định. Vui lòng kiểm tra dịch vụ API.')
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(response)
    throw new ApiClientError(detail, response.status)
  }
  return response.json()
}

export async function triggerAuditProcess(contractId, { baseUrl, fetchImpl = fetch } = {}) {
  const url = buildUrl(`/api/v1/audit/process/${encodeURIComponent(contractId)}`, baseUrl)

  let response
  try {
    response = await fetchImpl(url, { method: 'POST' })
  } catch {
    throw new ApiClientError('Không thể kết nối tới máy chủ để bắt đầu quy trình thẩm định.')
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(response)
    throw new ApiClientError(detail, response.status)
  }
  return response.json()
}

export async function fetchAuditResult(
  contractId,
  { includeTrace = true, baseUrl, fetchImpl = fetch } = {},
) {
  const query = includeTrace ? '?include_trace=true' : '?include_trace=false'
  const url = buildUrl(`/api/v1/audit/result/${encodeURIComponent(contractId)}${query}`, baseUrl)

  let response
  try {
    response = await fetchImpl(url, { method: 'GET' })
  } catch {
    throw new ApiClientError('Mất kết nối khi kiểm tra tiến độ thẩm định từ máy chủ.')
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(response)
    throw new ApiClientError(detail, response.status)
  }
  return response.json()
}

export async function fetchContractPreview(
  contractId,
  { fieldName = null, baseUrl, fetchImpl = fetch } = {},
) {
  const query = fieldName ? `?field_name=${encodeURIComponent(fieldName)}` : ''
  const url = buildUrl(`/api/v1/contracts/${encodeURIComponent(contractId)}/preview${query}`, baseUrl)

  let response
  try {
    response = await fetchImpl(url, { method: 'GET' })
  } catch {
    throw new ApiClientError('Không thể tải bản chiếu tài liệu từ máy chủ.')
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(response)
    throw new ApiClientError(detail, response.status)
  }
  return response.json()
}
