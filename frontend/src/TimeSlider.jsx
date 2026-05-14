import React from 'react'

const KST_OFFSET_MIN = 9 * 60

function toKstISO(date) {
  // Date(UTC ms) → 'YYYY-MM-DDTHH:00:00+09:00'
  // shift by +9h then use UTC components — local TZ가 무엇이든 정확.
  const kst = new Date(date.getTime() + KST_OFFSET_MIN * 60 * 1000)
  const y = kst.getUTCFullYear()
  const m = String(kst.getUTCMonth() + 1).padStart(2, '0')
  const d = String(kst.getUTCDate()).padStart(2, '0')
  const h = String(kst.getUTCHours()).padStart(2, '0')
  return `${y}-${m}-${d}T${h}:00:00+09:00`
}

function fromKstISO(iso) {
  return new Date(iso)
}

export function TimeSlider({ refTime, setRefTime, horizon, setHorizon, minISO, maxISO }) {
  const minMs = fromKstISO(minISO).getTime()
  const maxMs = fromKstISO(maxISO).getTime()
  const curMs = fromKstISO(refTime).getTime()
  const onChange = (e) => {
    const ms = Number(e.target.value)
    const d = new Date(ms)
    setRefTime(toKstISO(d))
  }
  const stepHr = 60 * 60 * 1000
  return (
    <>
      <label>기준 시각</label>
      <input
        type="range"
        min={minMs}
        max={maxMs}
        step={stepHr}
        value={curMs}
        onChange={onChange}
      />
      <span style={{ minWidth: 180, fontVariantNumeric: 'tabular-nums', fontSize: 12 }}>
        {refTime.replace('+09:00', ' KST')}
      </span>
      <div className="horizon-toggle">
        <button
          className={horizon === 6 ? 'active' : ''}
          onClick={() => setHorizon(6)}
        >향후 6h</button>
        <button
          className={horizon === 24 ? 'active' : ''}
          onClick={() => setHorizon(24)}
        >향후 24h</button>
      </div>
    </>
  )
}
