import { useMemo, useState } from 'react'
import { Activity, AlertTriangle, Cpu, Gauge, LocateFixed, Play, RefreshCw, ShieldAlert } from 'lucide-react'
import { operationsService } from '../../../services/operationsService'
import { getStatusTone } from '../portalUtils'
import {
  LOCATION_STATUS_LABELS,
  fetchDeviceLocation,
  validateBrowserCoordinates,
} from './simulatorGeolocation'

const SIMULATOR_SCENARIOS = [
  {
    id: 'collision',
    title: 'Severe High-Speed Collision',
    summary: 'Speed drops from 95 to 0 km/h with heavy G-force impact and rotational spike.',
    badge: 'CRASH SCENARIO',
    defaultVehicleSize: 'car',
    sensorData: {
      gsensor: [
        [0.1, 0.0, 1.0],
        [4.8, -3.5, 2.2],
        [7.9, -6.2, 3.4],
        [6.1, -4.8, 2.6],
        [0.8, -0.5, 1.1],
      ],
      gyro: [
        [0.02, 0.01, 0.02],
        [3.5, -2.8, 4.1],
        [6.2, -5.1, 7.4],
        [4.0, -3.2, 4.8],
        [0.1, 0.05, 0.05],
      ],
      gps_speed: [95.0, 65.0, 22.0, 5.0, 0.0],
      gyro_is_hd: true,
    },
  },
  {
    id: 'rollover',
    title: 'Rollover Crash',
    summary: 'Excessive angular velocity across all three gyroscope axes with high lateral acceleration.',
    badge: 'ROLLOVER SCENARIO',
    defaultVehicleSize: 'suv',
    sensorData: {
      gsensor: [
        [0.1, 0.0, 1.0],
        [3.2, 4.5, 0.3],
        [5.8, 7.4, -0.9],
        [4.9, 6.2, -0.6],
        [1.2, 2.1, 0.2],
      ],
      gyro: [
        [0.1, 0.1, 0.1],
        [5.4, 6.1, 4.9],
        [8.5, 9.2, 7.8],
        [6.8, 7.1, 6.0],
        [1.5, 1.8, 1.2],
      ],
      gps_speed: [72.0, 54.0, 31.0, 12.0, 0.0],
      gyro_is_hd: true,
    },
  },
  {
    id: 'normal',
    title: 'Normal Smooth Driving',
    summary: 'Smooth velocity profile with standard gravity (~1G on Z-axis) and minimal rotation.',
    badge: 'BASELINE NORMAL',
    defaultVehicleSize: 'car',
    sensorData: {
      gsensor: [
        [0.02, 0.01, 0.98],
        [0.03, -0.02, 1.01],
        [0.01, 0.02, 0.99],
        [0.02, 0.01, 1.0],
        [0.01, 0.0, 0.99],
      ],
      gyro: [
        [0.01, 0.0, 0.01],
        [0.02, 0.01, 0.0],
        [0.01, -0.01, 0.01],
        [0.0, 0.01, 0.0],
        [0.01, 0.0, 0.01],
      ],
      gps_speed: [48.0, 49.0, 50.0, 49.5, 50.0],
      gyro_is_hd: false,
    },
  },
  {
    id: 'braking',
    title: 'Sudden Hard Braking (Near-Miss)',
    summary: 'Rapid speed reduction without destructive impact force or rollover rotation.',
    badge: 'NEAR-MISS',
    defaultVehicleSize: 'car',
    sensorData: {
      gsensor: [
        [0.05, 0.01, 0.99],
        [-0.65, 0.03, 0.98],
        [-0.85, 0.04, 0.97],
        [-0.72, 0.02, 0.99],
        [-0.15, 0.01, 1.0],
      ],
      gyro: [
        [0.02, 0.01, 0.01],
        [0.08, -0.05, 0.04],
        [0.11, -0.07, 0.05],
        [0.06, -0.03, 0.02],
        [0.02, 0.01, 0.01],
      ],
      gps_speed: [68.0, 52.0, 34.0, 18.0, 4.0],
      gyro_is_hd: true,
    },
  },
]

const VEHICLE_SIZE_OPTIONS = ['car', 'suv', 'truck', 'motorcycle', 'van', 'bus']

export function AdminAiSimulatorPanel({ token, onBanner }) {
  const [selectedId, setSelectedId] = useState(SIMULATOR_SCENARIOS[0].id)
  const [coords, setCoords] = useState(null)
  const [locationStatus, setLocationStatus] = useState('idle')
  const [locationError, setLocationError] = useState('')
  const [vehicleSize, setVehicleSize] = useState(SIMULATOR_SCENARIOS[0].defaultVehicleSize)
  const [addressLabel, setAddressLabel] = useState('')
  const [running, setRunning] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')
  const [result, setResult] = useState(null)

  const scenario = useMemo(
    () => SIMULATOR_SCENARIOS.find((s) => s.id === selectedId) || SIMULATOR_SCENARIOS[0],
    [selectedId],
  )

  const handleSelectScenario = (item) => {
    setSelectedId(item.id)
    setVehicleSize(item.defaultVehicleSize)
    setErrorMsg('')
  }

  const handleFetchLocation = async () => {
    setLocationError('')
    setErrorMsg('')
    setLocationStatus('fetching')
    const outcome = await fetchDeviceLocation(typeof navigator !== 'undefined' ? navigator.geolocation : null)
    setLocationStatus(outcome.status)
    if (outcome.ok) {
      setCoords(outcome.coords)
    } else {
      setCoords(null)
      setLocationError(outcome.message)
    }
  }

  const handleTransmit = async (evt) => {
    evt.preventDefault()
    setErrorMsg('')
    const coordCheck = validateBrowserCoordinates(coords?.latitude, coords?.longitude)
    if (!coordCheck.valid) {
      setErrorMsg('Please click "Fetch My Location" to obtain valid device coordinates before running the simulation.')
      return
    }
    if (!VEHICLE_SIZE_OPTIONS.includes(vehicleSize)) {
      setErrorMsg('Select a valid vehicle size.')
      return
    }

    setRunning(true)
    try {
      const response = await operationsService.runMlAdvisorySimulator(token, {
        latitude: coordCheck.latitude,
        longitude: coordCheck.longitude,
        scenario_name: scenario.title,
        address_label: addressLabel.trim() || undefined,
        sensor_data: {
          ...scenario.sensorData,
          vehiclesize: vehicleSize,
        },
      })
      setResult(response)
      onBanner({
        type: response?.accident_detected ? 'warn' : 'live',
        text: response?.accident_detected
          ? `Simulation complete: ${response.prediction_label} (${(response.accident_probability * 100).toFixed(1)}%). Advisory only — no incident created.`
          : `Simulation complete: ${response.prediction_label} (${(response.accident_probability * 100).toFixed(1)}%). No operational records modified.`,
      })
    } catch (err) {
      const msg = err?.message || 'ML simulation failed.'
      setErrorMsg(msg)
      onBanner({ type: 'error', text: msg })
    } finally {
      setRunning(false)
    }
  }

  const peakG = useMemo(() => {
    const mags = scenario.sensorData.gsensor.map(([x, y, z]) => Math.sqrt(x * x + y * y + z * z))
    return Math.max(...mags).toFixed(2)
  }, [scenario])

  const peakGyro = useMemo(() => {
    const mags = scenario.sensorData.gyro.map(([x, y, z]) => Math.sqrt(x * x + y * y + z * z))
    return Math.max(...mags).toFixed(2)
  }, [scenario])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <Cpu size={18} />
              AI Accident Detection Simulator
            </h2>
            <p className="portal-muted" style={{ margin: '0.2rem 0 0' }}>
              Test the Random Forest ML classifier with vehicle sensor telemetry.
            </p>
          </div>
          <span className="portal-badge portal-badge--warn">SIMULATED ADVISORY ONLY</span>
        </div>

        <div className="portal-banner portal-banner--warn" style={{ marginBottom: '0.9rem' }}>
          <ShieldAlert size={16} />
          <span>
            Standalone ML Evaluation Tool: Tests hypothetical sensor conditions with the 29-feature Random Forest
            classifier. Simulation runs never create incidents, emergencies, dispatches, or external notifications.
          </span>
        </div>

        <div className="portal-grid-2" style={{ marginBottom: '1rem' }}>
          {SIMULATOR_SCENARIOS.map((item) => {
            const active = item.id === selectedId
            return (
              <button
                key={item.id}
                type="button"
                className={`portal-list-item ${active ? 'is-selected' : ''}`}
                onClick={() => handleSelectScenario(item)}
                style={{ textAlign: 'left' }}
              >
                <div className="portal-card__header" style={{ marginBottom: '0.25rem' }}>
                  <strong>{item.title}</strong>
                  <span className={`portal-badge portal-badge--${active ? 'warn' : 'neutral'}`}>{item.badge}</span>
                </div>
                <div className="portal-muted">{item.summary}</div>
              </button>
            )
          })}
        </div>

        <form onSubmit={handleTransmit} style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
          <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
            <div className="portal-card__header" style={{ marginBottom: '0.45rem' }}>
              <strong style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                <LocateFixed size={15} />
                Device Geolocation
              </strong>
              <span
                className={`portal-badge portal-badge--${
                  locationStatus === 'fetched'
                    ? 'live'
                    : locationStatus === 'idle' || locationStatus === 'fetching'
                      ? 'warn'
                      : 'error'
                }`}
              >
                {LOCATION_STATUS_LABELS[locationStatus] || LOCATION_STATUS_LABELS.idle}
              </span>
            </div>

            <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
              {coords ? (
                <div className="portal-muted">
                  Coordinates: <strong>{coords.latitude}</strong>, <strong>{coords.longitude}</strong>
                  {coords.accuracyMeters !== null ? ` (±${coords.accuracyMeters} m)` : ''}
                </div>
              ) : (
                <div className="portal-muted">
                  Click <strong>Fetch My Location</strong> to retrieve real device GPS coordinates via browser
                  geolocation.
                </div>
              )}

              <button
                type="button"
                className="portal-btn-sm portal-btn-sm--lavender"
                onClick={handleFetchLocation}
                disabled={locationStatus === 'fetching' || running}
              >
                {locationStatus === 'fetched' ? <RefreshCw size={14} /> : <LocateFixed size={14} />}
                {locationStatus === 'fetching'
                  ? 'Fetching location...'
                  : locationStatus === 'fetched'
                    ? 'Refresh Location'
                    : 'Fetch My Location'}
              </button>
            </div>

            {locationError && (
              <div className="portal-banner portal-banner--error" role="alert" style={{ marginTop: '0.6rem', marginBottom: 0 }}>
                <AlertTriangle size={15} />
                <span>{locationError}</span>
              </div>
            )}
          </div>

          <div className="portal-grid-2">
            <div className="portal-field">
              <label htmlFor="sim-vehicle-size">Vehicle Size</label>
              <select
                id="sim-vehicle-size"
                className="portal-select"
                value={vehicleSize}
                onChange={(e) => setVehicleSize(e.target.value)}
              >
                {VEHICLE_SIZE_OPTIONS.map((sz) => (
                  <option key={sz} value={sz}>
                    {sz.toUpperCase()}
                  </option>
                ))}
              </select>
            </div>
            <div className="portal-field">
              <label htmlFor="sim-label">Simulated Location Label (optional)</label>
              <input
                id="sim-label"
                className="portal-input"
                value={addressLabel}
                onChange={(e) => setAddressLabel(e.target.value)}
                placeholder="e.g. Current Test Location"
              />
            </div>
          </div>

          <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
            <div className="portal-card__header" style={{ marginBottom: '0.45rem' }}>
              <strong style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                <Activity size={15} />
                Sensor Telemetry Preview ({scenario.title})
              </strong>
              <span className="portal-badge portal-badge--neutral">
                HD Gyro: {scenario.sensorData.gyro_is_hd ? 'ENABLED' : 'STANDARD'} • Peak {peakG}G / {peakGyro} rad/s
              </span>
            </div>
            <div className="portal-grid-3" style={{ fontSize: '0.84rem' }}>
              <div>
                <strong>GPS Speeds (km/h)</strong>
                <div className="portal-muted" style={{ marginTop: '0.25rem', fontFamily: 'monospace' }}>
                  [{scenario.sensorData.gps_speed.join(', ')}]
                </div>
              </div>
              <div>
                <strong>G-Force Triples [X, Y, Z]</strong>
                <div className="portal-muted" style={{ marginTop: '0.25rem', fontFamily: 'monospace' }}>
                  {scenario.sensorData.gsensor.map((t, idx) => (
                    <div key={idx}>[{t.join(', ')}]</div>
                  ))}
                </div>
              </div>
              <div>
                <strong>Gyroscope Triples [X, Y, Z]</strong>
                <div className="portal-muted" style={{ marginTop: '0.25rem', fontFamily: 'monospace' }}>
                  {scenario.sensorData.gyro.map((t, idx) => (
                    <div key={idx}>[{t.join(', ')}]</div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {errorMsg && (
            <div className="portal-banner portal-banner--error" role="alert">
              <AlertTriangle size={16} />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="portal-actions-row">
            <button
              type="submit"
              className="portal-btn-sm portal-btn-sm--primary"
              disabled={running || !coords}
            >
              <Play size={14} />
              {running ? 'Running Random Forest Model...' : 'Transmit Sensor Data & Run AI Model'}
            </button>
          </div>
        </form>
      </div>

      {result && (
        <div className="portal-card">
          <div className="portal-card__header">
            <strong style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <Gauge size={16} />
              Model Inference Output ({result.scenario_name || scenario.title})
            </strong>
            <div className="portal-actions-row">
              <span className="portal-badge portal-badge--warn">ML ADVISORY (SIMULATED)</span>
              <span
                className={`portal-badge portal-badge--${
                  result.accident_detected ? 'error' : 'live'
                }`}
              >
                {result.prediction_label}
              </span>
            </div>
          </div>

          <div className="portal-grid-3" style={{ marginBottom: '0.75rem' }}>
            <div>
              <div className="portal-muted">Crash Probability</div>
              <strong>{((result.accident_probability || 0) * 100).toFixed(2)}%</strong>
            </div>
            <div>
              <div className="portal-muted">Validated Threshold</div>
              <strong>{((result.model_threshold || 0) * 100).toFixed(2)}%</strong>
            </div>
            <div>
              <div className="portal-muted">Risk Classification</div>
              <span className={`portal-badge portal-badge--${getStatusTone(result.risk_level)}`}>
                {result.risk_level}
              </span>
            </div>
          </div>

          {result.telemetry_summary && (
            <div className="portal-muted" style={{ marginBottom: '0.6rem' }}>
              Telemetry Evaluated: {result.telemetry_summary.sample_count} samples • Vehicle:{' '}
              {String(result.telemetry_summary.vehiclesize || '').toUpperCase()} • HD Gyro:{' '}
              {result.telemetry_summary.gyro_is_hd ? 'Yes' : 'No'} • Speed Range:{' '}
              {result.telemetry_summary.speed_min}–{result.telemetry_summary.speed_max} km/h (Drop:{' '}
              {result.telemetry_summary.speed_drop} km/h) • Location: {result.telemetry_summary.latitude},{' '}
              {result.telemetry_summary.longitude}
            </div>
          )}

          <div className="portal-banner portal-banner--live" style={{ marginBottom: 0 }}>
            <span>{result.disclaimer}</span>
          </div>
        </div>
      )}
    </div>
  )
}
