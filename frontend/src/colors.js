// 3단계 색상 매핑 — 모델 threshold 기반 (임의 고정값 제거)
//   심각: score ≥ precision_threshold (precision ≥ 0.7 보장) → 빨강
//   경계: recall_threshold ≤ score < precision_threshold (recall ≥ 0.9) → 주황
//   안전: score < recall_threshold → 초록
export function colorForScore(score, recallT, precisionT) {
  if (score == null) return '#bbbbbb'
  if (score >= precisionT) return '#e74c3c'   // 심각
  if (score >= recallT) return '#f39c12'      // 경계
  return '#2ecc71'                            // 안전
}

export const TIER_LABEL = { high: '심각', medium: '경계', low: '안전' }
export const TIER_COLOR = { high: '#e74c3c', medium: '#f39c12', low: '#2ecc71' }

export function legendItems(recallT, precisionT) {
  const fmt = (x) => (x == null ? '?' : x.toFixed(3))
  return [
    { color: '#e74c3c', label: `심각 (≥ ${fmt(precisionT)})` },
    { color: '#f39c12', label: `경계 (${fmt(recallT)}–${fmt(precisionT)})` },
    { color: '#2ecc71', label: `안전 (< ${fmt(recallT)})` },
  ]
}
