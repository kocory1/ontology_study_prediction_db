import React, { useEffect, useState } from 'react'
import { FireMap } from './Map.jsx'
import { TimeSlider } from './TimeSlider.jsx'
import { RegionDetail } from './RegionDetail.jsx'
import { fetchGeojson } from './api.js'

const MIN_ISO = '2025-01-01T00:00:00+09:00'
const MAX_ISO = '2026-05-10T21:00:00+09:00'
const DEFAULT_REF = '2026-01-22T14:00:00+09:00'  // 곡성 사건 시각

export default function App() {
  const [refTime, setRefTime] = useState(DEFAULT_REF)
  const [horizon, setHorizon] = useState(24)
  const [geojson, setGeojson] = useState(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancel = false
    setLoading(true)
    setError(null)
    fetchGeojson(refTime, horizon)
      .then((fc) => { if (!cancel) setGeojson(fc) })
      .catch((e) => { if (!cancel) setError(e.message) })
      .finally(() => { if (!cancel) setLoading(false) })
    return () => { cancel = true }
  }, [refTime, horizon])

  const meta = geojson?.meta
  const counts = geojson?.features?.reduce((acc, f) => {
    const t = f.properties.risk_tier
    acc[t] = (acc[t] || 0) + 1
    return acc
  }, {})

  return (
    <div className="app">
      <div className="header">
        <h1>광주·전남 산불 위험도 예측 (RF + 24 feature, v0)</h1>
        <div className="meta">
          {meta && `경계 ${(meta.recall_threshold ?? meta.threshold).toFixed(3)} · 심각 ${(meta.precision_threshold ?? 0).toFixed(3)} · `}
          {counts && `심각 ${counts.high || 0} · 경계 ${counts.medium || 0} · 안전 ${counts.low || 0}`}
        </div>
      </div>
      <div className="map-area">
        <FireMap geojson={geojson} onSelect={setSelected} selected={selected} />
        {loading && (
          <div className="loading-overlay">
            <div className="pill">예측 중…</div>
          </div>
        )}
        {error && (
          <div className="loading-overlay">
            <div className="pill" style={{ background: '#e74c3c' }}>오류: {error}</div>
          </div>
        )}
      </div>
      <div className="sidebar">
        <RegionDetail properties={selected} referenceTime={refTime} horizon={horizon} />
      </div>
      <div className="footer">
        <TimeSlider
          refTime={refTime}
          setRefTime={setRefTime}
          horizon={horizon}
          setHorizon={setHorizon}
          minISO={MIN_ISO}
          maxISO={MAX_ISO}
        />
      </div>
    </div>
  )
}
