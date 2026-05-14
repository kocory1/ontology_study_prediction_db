const BASE = '/api'

export async function fetchGeojson(referenceTime, window) {
  const u = new URL(BASE + '/geojson', window?.location?.origin || 'http://localhost')
  u.searchParams.set('reference_time', referenceTime)
  u.searchParams.set('window', String(window))
  const r = await fetch(u.pathname + u.search)
  if (!r.ok) throw new Error('geojson 요청 실패')
  return r.json()
}

export async function fetchEvents({ sido, year, limit = 500 } = {}) {
  const params = new URLSearchParams()
  if (sido) params.set('sido', sido)
  if (year) params.set('year', String(year))
  params.set('limit', String(limit))
  const r = await fetch(`${BASE}/events?${params}`)
  if (!r.ok) throw new Error('events 요청 실패')
  return r.json()
}

export async function fetchPredict(regionCode, referenceTime, w) {
  const params = new URLSearchParams({
    region_code: regionCode,
    reference_time: referenceTime,
    window: String(w),
  })
  const r = await fetch(`${BASE}/predict?${params}`)
  if (!r.ok) throw new Error('predict 요청 실패')
  return r.json()
}

export async function fetchRegionDetail(regionCode, referenceTime, w, compareOffset) {
  const params = new URLSearchParams({
    region_code: regionCode,
    reference_time: referenceTime,
    window: String(w),
    compare_offset: compareOffset,
  })
  const r = await fetch(`${BASE}/region/detail?${params}`)
  if (!r.ok) throw new Error('region detail 요청 실패')
  return r.json()
}
