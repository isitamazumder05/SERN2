import { useEffect, useMemo } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { MapContainer, Marker, Polyline, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import './OsmOperationsMap.css'

const DEFAULT_CENTER = [12.9716, 77.5946]

function makePinIcon(kind, label) {
  const safeLabel = String(label || '').slice(0, 3)
  return L.divIcon({
    className: 'sern-marker-wrapper',
    html: `<div class="sern-marker sern-marker--${kind}">${safeLabel}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    popupAnchor: [0, -14],
  })
}

function MapViewportSync({ focusPoint }) {
  const map = useMap()
  useEffect(() => {
    if (
      focusPoint &&
      Number.isFinite(Number(focusPoint.latitude)) &&
      Number.isFinite(Number(focusPoint.longitude))
    ) {
      map.setView([Number(focusPoint.latitude), Number(focusPoint.longitude)], map.getZoom(), {
        animate: true,
      })
    }
  }, [focusPoint, map])
  return null
}

function MapClickHandler({ enabled, onPickLocation }) {
  useMapEvents({
    click(evt) {
      if (enabled && onPickLocation) {
        onPickLocation(Number(evt.latlng.lat.toFixed(6)), Number(evt.latlng.lng.toFixed(6)))
      }
    },
  })
  return null
}

/**
 * Reusable OpenStreetMap operational map powered by Leaflet + React-Leaflet.
 * Renders real incident markers, ambulance telemetry locations, hospitals,
 * OSM Dijkstra polyline routes, and optional click-to-pick location selection.
 */
export function OsmOperationsMap({
  height = 360,
  center = DEFAULT_CENTER,
  zoom = 12,
  focusPoint = null,
  incidents = [],
  ambulances = [],
  hospitals = [],
  pickedPoint = null,
  routes = [],
  pickMode = false,
  onPickLocation = null,
}) {
  const icons = useMemo(
    () => ({
      incident: makePinIcon('incident', 'INC'),
      ambulance: makePinIcon('ambulance', 'AMB'),
      hospital: makePinIcon('hospital', 'H'),
      picked: makePinIcon('picked', 'PIN'),
    }),
    [],
  )

  const initialCenter = useMemo(() => {
    if (
      focusPoint &&
      Number.isFinite(Number(focusPoint.latitude)) &&
      Number.isFinite(Number(focusPoint.longitude))
    ) {
      return [Number(focusPoint.latitude), Number(focusPoint.longitude)]
    }
    return center
  }, [focusPoint, center])

  return (
    <div className="osm-map-card">
      <div className="osm-map-frame" style={{ height }}>
        {pickMode && (
          <div className="osm-map-hint">Click anywhere on the map to set GPS coordinates</div>
        )}
        <MapContainer center={initialCenter} zoom={zoom} scrollWheelZoom style={{ height: '100%', width: '100%' }}>
          <TileLayer
            attribution="&copy; OpenStreetMap contributors"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <MapViewportSync focusPoint={focusPoint} />
          <MapClickHandler enabled={pickMode} onPickLocation={onPickLocation} />

          {incidents
            .filter((inc) => Number.isFinite(Number(inc.latitude)) && Number.isFinite(Number(inc.longitude)))
            .map((inc) => (
              <Marker
                key={`inc-${inc.id}`}
                position={[Number(inc.latitude), Number(inc.longitude)]}
                icon={icons.incident}
              >
                <Popup>
                  <strong>{inc.reference_code || `Incident #${inc.id}`}</strong>
                  <br />
                  {inc.category} • {inc.severity}
                  <br />
                  Status: {inc.status}
                </Popup>
              </Marker>
            ))}

          {ambulances
            .filter((amb) => Number.isFinite(Number(amb.latitude)) && Number.isFinite(Number(amb.longitude)))
            .map((amb) => (
              <Marker
                key={`amb-${amb.id}`}
                position={[Number(amb.latitude), Number(amb.longitude)]}
                icon={icons.ambulance}
              >
                <Popup>
                  <strong>{amb.ambulance_code || amb.registration_number}</strong>
                  <br />
                  {amb.vehicle_type} • {amb.status}
                  <br />
                  GPS: {amb.location_freshness || 'UNKNOWN'}
                </Popup>
              </Marker>
            ))}

          {hospitals
            .filter((hosp) => Number.isFinite(Number(hosp.latitude)) && Number.isFinite(Number(hosp.longitude)))
            .map((hosp) => (
              <Marker
                key={`hosp-${hosp.id}`}
                position={[Number(hosp.latitude), Number(hosp.longitude)]}
                icon={icons.hospital}
              >
                <Popup>
                  <strong>{hosp.name}</strong>
                  <br />
                  {hosp.availability_status} • General {hosp.general_beds_available} / ICU {hosp.icu_beds_available}
                  <br />
                  Capacity: {hosp.capacity_freshness || 'UNKNOWN'}
                </Popup>
              </Marker>
            ))}

          {pickedPoint &&
            Number.isFinite(Number(pickedPoint.latitude)) &&
            Number.isFinite(Number(pickedPoint.longitude)) && (
              <Marker
                position={[Number(pickedPoint.latitude), Number(pickedPoint.longitude)]}
                icon={icons.picked}
              >
                <Popup>
                  Selected Coordinates: {Number(pickedPoint.latitude).toFixed(5)},{' '}
                  {Number(pickedPoint.longitude).toFixed(5)}
                </Popup>
              </Marker>
            )}

          {routes
            .filter((r) => Array.isArray(r?.latlngs) && r.latlngs.length >= 2)
            .map((route, idx) => (
              <Polyline
                key={route.id || `route-${idx}`}
                positions={route.latlngs}
                pathOptions={{
                  color: route.color || '#6455a6',
                  weight: route.weight || 4,
                  opacity: 0.9,
                  dashArray: route.dashArray || undefined,
                }}
              >
                {route.label && <Popup>{route.label}</Popup>}
              </Polyline>
            ))}
        </MapContainer>
      </div>

      <div className="osm-map-legend">
        <div className="osm-map-legend__items">
          <span>
            <i className="osm-legend-dot" style={{ background: '#d64555' }} /> Incidents ({incidents.length})
          </span>
          <span>
            <i className="osm-legend-dot" style={{ background: '#6455a6' }} /> Ambulances ({ambulances.length})
          </span>
          <span>
            <i className="osm-legend-dot" style={{ background: '#15805d' }} /> Hospitals ({hospitals.length})
          </span>
        </div>
        <span>Map data &copy; OpenStreetMap contributors</span>
      </div>
    </div>
  )
}
