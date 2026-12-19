# Weather Intelligence

Experimental Home Assistant integration (0.1.0-alpha.2, experimental).

Install by copying custom_components/weather_intelligence into your HA config/custom_components directory, restart HA and add Weather Intelligence under Devices & services. Public repositories can also be added as a HACS custom integration repository using the main branch if no release exists.

Configure weather providers, local observation entities, warning entities and optional lightning/radar entities. Sources are selected independently per parameter by latest valid HA report. Multiple transports of a single station are not independent measurements. Forecast snapshots and observations are retained in HA private storage for 30 days by default. Temperature MAE is evaluated using archived forecasts with approximately 1, 6, 12 and 24 hours lead time; no score is shown before matching samples exist.

The Bubble Card example in frontend/ is an initial composition requiring Bubble Card, not a standalone card. Radar motion analysis, ensemble fusion, winter sensor validation and precipitation scoring remain planned. No credentials or personal entity IDs are included.

This version has not yet been tested in a live HA instance.

## Alpha test notes

Back up HA first. Rain total starts at zero and ignores counter jumps on source switches/resets; rainfall during a switch may be lost. Freshness uses HA report time, not guaranteed device acquisition time. Warning deduplication is conservative and assumes configured warning sources cover the same area if area metadata is absent. Temperature accuracy is the only implemented forecast metric. No radar or lightning analysis yet. Check logs and report errors before production use.

## Bundled dashboard card

Install Bubble Card separately as a prerequisite. Weather Intelligence automatically registers its bundled JS when the integration is configured. Refresh the browser after HA restart and add a manual dashboard card:

```yaml
type: custom:weather-intelligence-card
```

Optional keys: `temperature_entity`, `humidity_entity`, `wind_entity`, `pressure_entity`, `warning_entity`, `show_warnings`, `accuracy_entities` (list), `name`, and `bubble_options` (passed to the primary Bubble Card). Override entity IDs if HA assigns different names. The card wraps actual Bubble Card elements; it is not a Bubble Card Module Store module. If automatic frontend loading is delayed or unavailable, add `/weather_intelligence/weather-intelligence-card.js` as a JavaScript module resource manually. Frontend runtime compatibility still requires live testing.
