# Weather Intelligence

Experimental Home Assistant integration (0.1.0-alpha.1, experimental).

Install by copying custom_components/weather_intelligence into your HA config/custom_components directory, restart HA and add Weather Intelligence under Devices & services. Public repositories can also be added as a HACS custom integration repository using the main branch if no release exists.

Configure weather providers, local observation entities, warning entities and optional lightning/radar entities. Sources are selected independently per parameter by latest valid HA report. Multiple transports of a single station are not independent measurements. Forecast snapshots and observations are retained in HA private storage for 30 days by default. Temperature MAE is evaluated using archived forecasts with approximately 1, 6, 12 and 24 hours lead time; no score is shown before matching samples exist.

The Bubble Card example in frontend/ is an initial composition requiring Bubble Card, not a standalone card. Radar motion analysis, ensemble fusion, winter sensor validation and precipitation scoring remain planned. No credentials or personal entity IDs are included.

This version has not yet been tested in a live HA instance.

## Alpha test notes

Back up HA first. Rain total starts at zero and ignores counter jumps on source switches/resets; rainfall during a switch may be lost. Freshness uses HA report time, not guaranteed device acquisition time. Warning deduplication is conservative and assumes configured warning sources cover the same area if area metadata is absent. Temperature accuracy is the only implemented forecast metric. No radar or lightning analysis yet. Check logs and report errors before production use.
