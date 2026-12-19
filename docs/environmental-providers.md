# Environmental providers

Planned optional adapters, configured through entity selectors (no hard-coded entity IDs or mandatory provider installations).

| Provider | Inputs | Purpose |
| --- | --- | --- |
| AirVisual | US AQI, Chinese AQI, dominant pollutant | Air quality |
| WAQI | AQI, pollutant subindices, station metadata | Air quality |
| OpenUV | current UV, maximum UV, ozone, protection window | UV exposure |
| Burze.dzis.net | hazard binary sensors, nearby lightning | Severe weather |
| Blitzortung | distance, azimuth, count | Lightning |
| SHMU | warning lists, radar images, forecast | Severe weather |
| MeteoAlarm | CAP alert attributes | Severe weather |

## Normalization and fusion

- Preserve AQI scale, source, station location and observation time; do not average different scales. Rank comparable stations using proximity and freshness when metadata exists; show disagreement rather than inventing a local measurement.
- WAQI pollutant values may be AQI subindices, not mass concentrations. Do not convert without verified metadata.
- Separate observed UV from modeled current UV and forecast maximum. Preserve source and timestamp. Use modeled UV as a labeled fallback, not an observed reading.
- Map Burze hazard entities to explicit user-configurable hazard types and distinguish active alerts from upcoming alerts. Preserve expiry and geographical scope when known. Merge duplicate official warnings conservatively; an off state from another provider is not a cancellation.
- Keep lightning observations distinct from official warnings and predicted storm risk. Do not sum counts across providers without event-level deduplication.
- Optional providers must not prevent core setup when unavailable. Unknown values must remain unknown.

## Frontend

Bubble Card module sections: air quality, UV, warnings, lightning and radar. Use existing theme variables and configurable sub-buttons. Display provenance and data age in details.

## Status

Design only; provider adapters, normalized entities and Bubble Card module are not yet implemented. Validate using fixtures and live HA before release.
