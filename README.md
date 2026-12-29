# Weather Intelligence

Experimental Home Assistant integration (0.1.0-alpha.2, experimental).

Install by copying custom_components/weather_intelligence into your HA config/custom_components directory, restart HA and add Weather Intelligence under Devices & services. Public repositories can also be added as a HACS custom integration repository using the main branch if no release exists.

Configure weather providers, local observation entities, warning entities and optional lightning/radar entities. Sources are selected independently per parameter by latest valid HA report. Multiple transports of a single station are not independent measurements. Forecast snapshots and observations are retained in HA private storage for 30 days by default. Temperature MAE is evaluated using archived forecasts with approximately 1, 6, 12 and 24 hours lead time; no score is shown before matching samples exist.

The Bubble Card example in frontend/ is an initial composition requiring Bubble Card, not a standalone card. No credentials or personal entity IDs are included.

This version has not yet been tested in a live HA instance.

## Alpha test notes

Back up HA first. Rain total starts at zero and ignores counter jumps on source switches/resets; rainfall during a switch may be lost. Freshness uses HA report time, not guaranteed device acquisition time. Warning deduplication is conservative and assumes configured warning sources cover the same area if area metadata is absent. Temperature accuracy is the only implemented forecast metric. No radar or lightning analysis yet. Check logs and report errors before production use.

## Bundled dashboard card

Install Bubble Card separately as a prerequisite. Weather Intelligence automatically registers its bundled JS when the integration is configured. Refresh the browser after HA restart and add a manual dashboard card:

```yaml
type: custom:weather-intelligence-card
```

The hourly precipitation panel shows the forecast interval, estimated amount, and station rate or icing flag. Expand calibration to see shared wet and dry hours and the current provider weights. Set `show_precipitation: false` to hide the panel, or override its station entities with `rain_total_entity` and `rain_rate_entity`.

Optional keys: `temperature_entity`, `humidity_entity`, `wind_entity`, `pressure_entity`, `warning_entity`, `show_warnings`, `accuracy_entities` (list), `name`, and `bubble_options` (passed to the primary Bubble Card). Override entity IDs if HA assigns different names. The card wraps actual Bubble Card elements; it is not a Bubble Card Module Store module. If automatic frontend loading is delayed or unavailable, add `/weather_intelligence/weather-intelligence-card.js` as a JavaScript module resource manually. Frontend runtime compatibility still requires live testing.

## Hourly precipitation

The ensemble matches one-hour accumulations in millimetres and publishes each
amount at the UTC end of its interval. SHMÚ, Open-Meteo and Pirate Weather use
end timestamps. Met.no uses the start timestamp and contributes only when its
cached Locationforecast response has a `next_1_hours` amount at that timestamp.
Pirate Weather contributes liquid accumulation from its cached hourly response.
When a provider's cache format does not expose a verifiable hourly amount, that
provider is omitted from the precipitation blend for the affected hour.

Calibration compares the same observed hours for the providers contributing to
each forecast, at the nearest configured lead (1, 6, 12, 24 or 48 hours). It uses
equal weights until at least 20 hours overlap, including at least five wet and
five dry hours. A wet hour has at least 0.1 mm. The adaptive weight is proportional
to the inverse of `0.2 + wet MAE in mm + miss rate + false-alarm rate`. The
`next_hour_blend` attribute exposes the interval, evidence and applied weights.
The archive keeps both the equal-weight baseline and the published adaptive
forecast, with normalized scores separate from the legacy scores.

Provider references: [Met.no periods][met-periods], [Pirate Weather API fields][pw-fields],
[Pirate Weather hourly timestamp and output][pw-hourly] and
[example of Pirate Weather deaccumulation at model valid time][pw-ingest].

[met-periods]: https://docs.api.met.no/doc/locationforecast/FAQ.html
[pw-fields]: https://docs.pirateweather.net/en/latest/API/data-blocks/
[pw-hourly]: https://github.com/Pirate-Weather/pirate-weather-code/blob/f21d0504f36599a9fe0408c3c6922981d13e658f/API/hourly/block.py#L1324-L1376
[pw-ingest]: https://github.com/Pirate-Weather/pirate-weather-code/blob/f21d0504f36599a9fe0408c3c6922981d13e658f/ingest/GFS_Local_Ingest.py#L337-L354
