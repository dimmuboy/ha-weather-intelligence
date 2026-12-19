# Weather Intelligence

Experimental Home Assistant integration (0.1.0, pre-alpha).

Install by copying custom_components/weather_intelligence into your HA config/custom_components directory, restart HA and add Weather Intelligence under Devices & services. Public repositories can also be added as a HACS custom integration repository once a release is available.

Configure weather providers, local observation entities, warning entities and optional lightning/radar entities. Sources are selected independently per parameter by latest valid HA report. Multiple transports of a single station are not independent measurements. Forecast snapshots and observations are retained in HA private storage for 30 days by default. Temperature MAE is evaluated using archived forecasts with approximately 1, 6, 12 and 24 hours lead time; no score is shown before matching samples exist.

The Bubble Card example in frontend/ is an initial composition requiring Bubble Card, not a standalone card. Radar motion analysis, ensemble fusion, winter sensor validation and precipitation scoring remain planned. No credentials or personal entity IDs are included.

This version has not yet been tested in a live HA instance.
