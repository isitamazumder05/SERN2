import { API_BASE_URL } from '../config/env'

export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

export function buildQueryString(params = {}) {
  const sp = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return
    sp.set(key, String(value))
  })
  const encoded = sp.toString()
  return encoded ? `?${encoded}` : ''
}

function normalizeUrl(path) {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  return `${API_BASE_URL}${normalizedPath}`
}

async function parseErrorResponse(response) {
  const contentType = response.headers.get('content-type') || ''
  let payload = null
  if (contentType.includes('application/json')) {
    try {
      payload = await response.json()
    } catch {
      payload = null
    }
  } else {
    const text = await response.text().catch(() => '')
    payload = text ? { detail: text } : null
  }

  let message = `Request failed with status ${response.status}.`
  if (payload) {
    if (typeof payload.detail === 'string') {
      message = payload.detail
    } else if (Array.isArray(payload.detail) && payload.detail.length > 0) {
      message = payload.detail.map((item) => item?.msg || JSON.stringify(item)).join('; ')
    } else if (typeof payload.message === 'string') {
      message = payload.message
    } else if (typeof payload.error === 'string') {
      message = payload.error
    }
  }
  return { message, payload }
}

/**
 * Shared HTTP client targeting the configured SERN backend API base URL.
 * Supports JSON payloads and multipart FormData cleanly.
 */
export async function apiRequest(path, options = {}) {
  const { method = 'GET', body, token, headers = {}, signal } = options
  const url = normalizeUrl(path)
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData

  const requestHeaders = {
    Accept: 'application/json',
    ...headers,
  }

  if (body !== undefined && !isFormData) {
    requestHeaders['Content-Type'] = 'application/json'
  }

  if (token) {
    requestHeaders.Authorization = `Bearer ${token}`
  }

  let response
  try {
    response = await fetch(url, {
      method,
      headers: requestHeaders,
      body: body !== undefined ? (isFormData ? body : JSON.stringify(body)) : undefined,
      signal,
    })
  } catch {
    throw new ApiError(
      'Unable to reach the SERN backend service. Please verify the API server is running.',
      0,
    )
  }

  const contentType = response.headers.get('content-type') || ''
  if (!response.ok) {
    const { message, payload } = await parseErrorResponse(response)
    throw new ApiError(message, response.status, payload)
  }

  if (contentType.includes('application/json')) {
    try {
      return await response.json()
    } catch {
      return null
    }
  }
  const text = await response.text().catch(() => '')
  return text ? { detail: text } : null
}

/**
 * Download protected binary/text responses (e.g., CSV/PDF exports or evidence media blobs)
 * using Authorization Bearer tokens rather than unsafe URL query tokens.
 */
export async function apiDownloadBlob(path, options = {}) {
  const { token, signal } = options
  const url = normalizeUrl(path)
  const requestHeaders = {}
  if (token) {
    requestHeaders.Authorization = `Bearer ${token}`
  }

  let response
  try {
    response = await fetch(url, { method: 'GET', headers: requestHeaders, signal })
  } catch {
    throw new ApiError(
      'Unable to reach the SERN backend service. Please verify the API server is running.',
      0,
    )
  }

  if (!response.ok) {
    const { message, payload } = await parseErrorResponse(response)
    throw new ApiError(message, response.status, payload)
  }

  const blob = await response.blob()
  const disposition = response.headers.get('content-disposition') || ''
  const match = disposition.match(/filename="?([^";]+)"?/i)
  return {
    blob,
    filename: match ? match[1] : null,
    contentType: response.headers.get('content-type') || blob.type || 'application/octet-stream',
  }
}
