/**
 * Centralized environment configuration for SERN 2.0 frontend.
 * No production backend URLs are hardcoded; configure via VITE_API_BASE_URL.
 */

const rawApiBase = (import.meta.env.VITE_API_BASE_URL || '/api').trim()

export const API_BASE_URL = rawApiBase.endsWith('/')
  ? rawApiBase.slice(0, -1)
  : rawApiBase

export const APP_CONFIG = {
  appName: 'SERN',
  appSubtitle: 'Emergency Response & Traffic Intelligence',
  apiBaseUrl: API_BASE_URL,
  themeStorageKey: 'sern_theme',
  authTokenKey: 'sern_access_token',
}
