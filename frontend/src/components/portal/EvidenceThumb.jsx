import { useEffect, useState } from 'react'
import { Image as ImageIcon } from 'lucide-react'
import { operationsService } from '../../services/operationsService'

export function EvidenceThumb({ token, incidentId, media }) {
  const [objectUrl, setObjectUrl] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    let localUrl = null
    if (!token || !incidentId || !media?.id) return undefined

    operationsService
      .fetchIncidentMediaBlob(token, incidentId, media.id)
      .then(({ blob }) => {
        if (!active) return
        localUrl = URL.createObjectURL(blob)
        setObjectUrl(localUrl)
      })
      .catch(() => {
        if (active) setFailed(true)
      })

    return () => {
      active = false
      if (localUrl) {
        URL.revokeObjectURL(localUrl)
      }
    }
  }, [token, incidentId, media?.id])

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.55rem',
        padding: '0.45rem 0.65rem',
        borderRadius: '10px',
        border: '1px solid var(--border-subtle)',
        background: 'var(--bg-surface-soft)',
      }}
    >
      {objectUrl && !failed ? (
        <a href={objectUrl} target="_blank" rel="noreferrer" title={`Open ${media.filename}`}>
          <img
            src={objectUrl}
            alt={media.filename || 'Incident evidence'}
            style={{ width: 52, height: 40, objectFit: 'cover', borderRadius: 6, display: 'block' }}
          />
        </a>
      ) : (
        <ImageIcon size={18} />
      )}
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: '0.78rem', fontWeight: 600, wordBreak: 'break-all' }}>{media.filename}</div>
        <div className="portal-muted">
          {Math.max(1, Math.round((media.file_size || media.size_bytes || 0) / 1024))} KB
        </div>
      </div>
    </div>
  )
}
