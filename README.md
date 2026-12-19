# Weather Intelligence for Home Assistant

Experimental custom integration for local weather observations, forecast verification and severe-weather alerts. No cloud account or additional container required.

Development status: pre-alpha. Not yet tested in a running Home Assistant instance.

## Design

- Configure arbitrary weather entities and measurement sources through the UI.
- Select the freshest valid observation independently per parameter; duplicate transports of one station are not independent measurements.
- Archive hourly forecasts with retrieval and valid times, evaluate against local observations.
- Merge weather warnings without suppressing unrelated hazards.
- Optional SHMÚ radar and Blitzortung inputs; Bubble Card module frontend.

No personal entity IDs, locations or credentials are bundled.
