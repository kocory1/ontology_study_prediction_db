import React, { useMemo } from 'react'
import { MapContainer, TileLayer, GeoJSON } from 'react-leaflet'
import { colorForScore, legendItems, TIER_LABEL } from './colors.js'

export function FireMap({ geojson, onSelect, selected }) {
  // Force re-render on geojson change via key
  const fcKey = geojson?.meta?.reference_time + '_' + geojson?.meta?.target_window_hours
  const recallT = geojson?.meta?.recall_threshold ?? geojson?.meta?.threshold
  const precisionT = geojson?.meta?.precision_threshold

  const styleFn = (feature) => {
    const s = feature.properties.rf_ranking_score
    const isSelected = selected && feature.properties.region_code == selected.region_code
    return {
      color: isSelected ? '#000' : '#666',
      weight: isSelected ? 2.5 : 0.5,
      fillColor: colorForScore(s, recallT, precisionT),
      fillOpacity: 0.65,
    }
  }

  const onEach = (feature, layer) => {
    const p = feature.properties
    const score = p.rf_ranking_score
    const tier = TIER_LABEL[p.risk_tier] ?? '-'
    const scoreStr = score == null ? '-' : score.toFixed(3)
    layer.bindTooltip(
      `<b>${p.region_name}</b> (${p.sigungu_name})<br/>score=${scoreStr} · ${tier}`,
      { sticky: true },
    )
    layer.on('click', () => onSelect && onSelect(p))
  }

  const legend = legendItems(recallT, precisionT)

  return (
    <MapContainer
      center={[35.0, 127.0]}
      zoom={8}
      style={{ height: '100%', width: '100%' }}
      preferCanvas={true}
    >
      <TileLayer
        attribution='&copy; OpenStreetMap'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {geojson && (
        <GeoJSON
          key={fcKey}
          data={geojson}
          style={styleFn}
          onEachFeature={onEach}
        />
      )}
      <div className="legend">
        <div style={{ fontWeight: 600, marginBottom: 4 }}>위험 등급</div>
        {legend.map((row) => (
          <div className="row" key={row.color}>
            <span className="swatch" style={{ background: row.color }} />
            <span>{row.label}</span>
          </div>
        ))}
      </div>
    </MapContainer>
  )
}
