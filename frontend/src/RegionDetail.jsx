import React, { useEffect, useState } from 'react'
import { TIER_COLOR, TIER_LABEL } from './colors.js'
import { fetchRegionDetail } from './api.js'

const FMT = (x, d = 3) => (x == null || Number.isNaN(x) ? '-' : Number(x).toFixed(d))

function TierBadge({ tier }) {
  if (!tier) return null
  return (
    <span className="tier-pill" style={{ background: TIER_COLOR[tier] || '#bbb' }}>
      {TIER_LABEL[tier] || '-'}
    </span>
  )
}

function SnapshotBlock({ title, snap }) {
  if (!snap) return null
  return (
    <div style={{ padding: '8px 10px', border: '1px solid #d0d7de', borderRadius: 6, marginBottom: 8 }}>
      <div style={{ fontWeight: 600, fontSize: 12, color: '#57606a', marginBottom: 4 }}>{title}</div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
        <TierBadge tier={snap.risk_tier} />
        <span style={{ fontVariantNumeric: 'tabular-nums', fontSize: 13 }}>
          score {FMT(snap.rf_ranking_score, 4)}
        </span>
      </div>
      <div className="score-row"><span className="label">건조도 (시계열)</span>
        <span className="value">{FMT(snap.dryness_class_signal, 3)}
          {snap.dryness_source === 'region_static_fallback' && (
            <span style={{ color: '#9a6700', marginLeft: 6, fontSize: 11 }}>(fallback)</span>
          )}
        </span>
      </div>
      <div className="score-row"><span className="label">기준 시각</span>
        <span className="value" style={{ fontSize: 11 }}>{snap.reference_time?.replace('+09:00','')}</span>
      </div>
    </div>
  )
}

export function RegionDetail({ properties, referenceTime, horizon }) {
  const [detail, setDetail] = useState(null)
  const [offset, setOffset] = useState('1h')
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState(null)

  // horizon에 맞춰 두 번째 토글 라벨/값을 결정 (6h horizon → 6h 비교, 24h horizon → 24h 비교)
  const horizonOffset = horizon === 6 ? '6h' : '24h'
  const horizonOffsetLabel = horizon === 6 ? '6시간 전 비교' : '24시간 전 비교'

  // horizon이 바뀌면 현재 offset이 1h가 아닌 경우 새 horizon offset으로 재설정
  useEffect(() => {
    if (offset !== '1h' && offset !== horizonOffset) {
      setOffset(horizonOffset)
    }
  }, [horizonOffset])

  useEffect(() => {
    if (!properties?.region_code || !referenceTime) {
      setDetail(null)
      return
    }
    let cancel = false
    setLoading(true)
    setErr(null)
    fetchRegionDetail(properties.region_code, referenceTime, horizon, offset)
      .then((d) => { if (!cancel) setDetail(d) })
      .catch((e) => { if (!cancel) setErr(e.message) })
      .finally(() => { if (!cancel) setLoading(false) })
    return () => { cancel = true }
  }, [properties?.region_code, referenceTime, horizon, offset])

  if (!properties) {
    return (
      <>
        <h2>지역 정보</h2>
        <p style={{ color: '#57606a', fontSize: 13 }}>지도에서 폴리곤을 클릭하면 상세 정보가 표시됩니다.</p>
      </>
    )
  }

  const p = properties

  return (
    <>
      <h2>예측 결과</h2>
      <p className="region-name">{p.region_name}</p>
      <p className="sigungu">{p.sido_name} · {p.sigungu_name}</p>

      <div style={{ display: 'flex', gap: 4, margin: '10px 0' }}>
        <button
          onClick={() => setOffset('1h')}
          style={{
            padding: '4px 10px', fontSize: 12, borderRadius: 4,
            border: '1px solid #d0d7de',
            background: offset === '1h' ? '#0969da' : '#fff',
            color: offset === '1h' ? '#fff' : '#24292f',
            cursor: 'pointer',
          }}>1시간 전 비교</button>
        <button
          onClick={() => setOffset(horizonOffset)}
          style={{
            padding: '4px 10px', fontSize: 12, borderRadius: 4,
            border: '1px solid #d0d7de',
            background: offset === horizonOffset ? '#0969da' : '#fff',
            color: offset === horizonOffset ? '#fff' : '#24292f',
            cursor: 'pointer',
          }}>{horizonOffsetLabel}</button>
      </div>

      {loading && <p style={{ color: '#57606a', fontSize: 12 }}>로딩 중…</p>}
      {err && <p style={{ color: '#cf222e', fontSize: 12 }}>오류: {err}</p>}

      {detail && (
        <>
          <SnapshotBlock title={`현재 (${detail.target_window_hours}h horizon)`} snap={detail.current} />
          <SnapshotBlock title={`${detail.compare_offset_hours}시간 전`} snap={detail.compare} />

          <div className="score-row">
            <span className="label">score 변화</span>
            <span className="value" style={{
              color: detail.score_delta > 0 ? '#cf222e' : detail.score_delta < 0 ? '#1a7f37' : '#57606a',
              fontWeight: 600,
            }}>
              {detail.score_delta > 0 ? '+' : ''}{FMT(detail.score_delta, 4)}
              {detail.tier_changed && <span style={{ marginLeft: 6, fontSize: 11 }}>· 등급 변동</span>}
            </span>
          </div>

          <h2 style={{ marginTop: 16 }}>임계값</h2>
          <div className="score-row"><span className="label">경계 (τ₁)</span><span className="value">{FMT(detail.thresholds.recall_threshold, 3)}</span></div>
          <div className="score-row"><span className="label">심각 (τ₂)</span><span className="value">{FMT(detail.thresholds.precision_threshold, 3)}</span></div>
        </>
      )}

      <h2 style={{ marginTop: 16 }}>region_code</h2>
      <code style={{ fontSize: 12 }}>{p.region_code}</code>
    </>
  )
}
