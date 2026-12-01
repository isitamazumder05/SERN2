export const GEOLOCATION_OPTIONS = {
  enableHighAccuracy: true,
  timeout: 10000,
  maximumAge: 30000,
}

export const LOCATION_STATUS_LABELS = {
  idle: 'Location not fetched',
  fetching: 'Fetching location...',
  fetched: 'Location fetched successfully',
  denied: 'Location permission denied',
  unavailable: 'Location unavailable',
  timeout: 'Location request timed out',
}

/**
 * Validate browser-provided coordinates without fabricating fallback values.
 */
export function validateBrowserCoordinates(latitude, longitude) {
  if (
    typeof latitude !== 'number' ||
    typeof longitude !== 'number' ||
    !Number.isFinite(latitude) ||
    !Number.isFinite(longitude)
  ) {
    return { valid: false, error: 'Browser returned invalid non-numeric coordinates.' }
  }
  if (latitude < -90 || latitude > 90) {
    return { valid: false, error: 'Returned latitude is outside valid range (-90 to 90).' }
  }
  if (longitude < -180 || longitude > 180) {
    return { valid: false, error: 'Returned longitude is outside valid range (-180 to 180).' }
  }
  return { valid: true, latitude, longitude }
}

/**
 * Map GeolocationPositionError codes cleanly to explicit status keys and explanations.
 */
export function mapGeolocationError(err) {
  const code = err?.code
  if (code === 1) {
    return {
      status: 'denied',
      message: 'Location permission denied. Allow location access in your browser and retry.',
    }
  }
  if (code === 3) {
    return {
      status: 'timeout',
      message: 'Location request timed out. Please retry fetching your current location.',
    }
  }
  return {
    status: 'unavailable',
    message: 'Location unavailable from device/browser services. Check location settings and retry.',
  }
}

/**
 * Request current device coordinates via navigator.geolocation without fallback coordinates.
 */
export function fetchDeviceLocation(geolocationApi) {
  return new Promise((resolve) => {
    if (!geolocationApi || typeof geolocationApi.getCurrentPosition !== 'function') {
      resolve({
        ok: false,
        status: 'unavailable',
        message: 'Browser geolocation is not supported in this environment.',
      })
      return
    }

    geolocationApi.getCurrentPosition(
      (position) => {
        const rawLat = position?.coords?.latitude
        const rawLon = position?.coords?.longitude
        const accuracy = position?.coords?.accuracy
        const check = validateBrowserCoordinates(rawLat, rawLon)
        if (!check.valid) {
          resolve({
            ok: false,
            status: 'unavailable',
            message: check.error,
          })
          return
        }
        resolve({
          ok: true,
          status: 'fetched',
          coords: {
            latitude: Number(check.latitude.toFixed(6)),
            longitude: Number(check.longitude.toFixed(6)),
            accuracyMeters: Number.isFinite(accuracy) ? Math.round(accuracy) : null,
          },
        })
      },
      (err) => {
        const mapped = mapGeolocationError(err)
        resolve({
          ok: false,
          status: mapped.status,
          message: mapped.message,
        })
      },
      GEOLOCATION_OPTIONS,
    )
  })
}
