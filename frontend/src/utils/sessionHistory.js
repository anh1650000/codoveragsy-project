/**
 * Lưu lịch sử các hồ sơ hợp đồng vừa thẩm định trong trình duyệt (localStorage).
 * Giúp người dùng mở lại nhanh kết quả đã có qua GET /api/v1/audit/result/{id}
 * mà không cần thêm endpoint hay thay đổi cơ sở dữ liệu backend.
 */

const STORAGE_KEY = 'contract_audit_recent_sessions_v1'
const MAX_ITEMS = 8

export function loadRecentContracts(storage = globalThis?.localStorage) {
  if (!storage) return []
  try {
    const raw = storage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item) => item && Number.isInteger(Number(item.contractId)))
  } catch {
    return []
  }
}

export function saveRecentContract(entry, storage = globalThis?.localStorage) {
  if (!storage || !entry || !entry.contractId) return []
  const id = Number(entry.contractId)
  if (!Number.isInteger(id) || id <= 0) return loadRecentContracts(storage)

  const current = loadRecentContracts(storage).filter((item) => Number(item.contractId) !== id)
  const nextItem = {
    contractId: id,
    fileName: entry.fileName || `Hồ sơ #${id}`,
    status: entry.status || 'DONE',
    overallResult: entry.overallResult || null,
    updatedAt: entry.updatedAt || new Date().toISOString(),
  }
  const updated = [nextItem, ...current].slice(0, MAX_ITEMS)
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify(updated))
  } catch {
    // Bỏ qua nếu trình duyệt chặn lưu localStorage (vd chế độ ẩn danh bị giới hạn)
  }
  return updated
}

export function removeRecentContract(contractId, storage = globalThis?.localStorage) {
  if (!storage) return []
  const id = Number(contractId)
  const updated = loadRecentContracts(storage).filter((item) => Number(item.contractId) !== id)
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify(updated))
  } catch {
    // Bỏ qua lỗi ghi storage
  }
  return updated
}
