/* Weather Intelligence — composition of native Bubble Card elements. */
class WeatherIntelligenceCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
    this._cards = [];
    this._generation = 0;
  }
  static getStubConfig() { return {}; }
  setConfig(config) {
    this._config = {...config};
    this._build();
  }
  set hass(hass) {
    this._hass = hass;
    for (const card of this._cards) card.hass = hass;
    this._updateNowcast();
    this._updateEnvironment();
    if (this._config && !this._cards.length && !this._building) this._build();
  }
  _updateNowcast() {
    if (!this._nowcast) return;
    const weather = this._config.weather_entity || "weather.weather_intelligence";
    const attrs = this._hass?.states[weather]?.attributes || {};
    const format = stamp => new Intl.DateTimeFormat(this._hass?.locale?.language || "en", {hour:"2-digit", minute:"2-digit", timeZone:this._hass?.config?.time_zone || undefined}).format(new Date(stamp*1000));
    const kinds = {snow:"Snow", rain:"Rain", mixed:"Mixed precipitation", hail:"Hail"};
    if (this._modelcast) {
      const events = (attrs.model_precipitation || []).filter(e => e.valid*1000 > Date.now());
      this._modelcast.textContent = events.length ? "Model forecast · " + events.map(e => (kinds[e.type] || "Precipitation") + " around " + format(e.valid) + " (" + e.support + "/" + e.providers + " models)").join(" · ") : "Model forecast · No agreed precipitation type in next 6 h";
    }
    const n = attrs.radar_nowcast;
    const age = n ? (Date.now()-Date.parse(n.timestamp))/60000 : Infinity;
    if (!n || !Number.isFinite(age) || age < 0 || age > 20) {
      this._nowcast.textContent = "Radar nowcast · Waiting for fresh radar data";
      return;
    }
    const h = attrs.hybrid_nowcast;
    const arrival = h?.arrival_timestamp;
    const remaining = Number.isFinite(arrival) ? Math.ceil((arrival*1000-Date.now())/60000) : null;
    const time = remaining > 0 ? new Intl.DateTimeFormat(this._hass?.locale?.language || "en", {
      hour:"2-digit", minute:"2-digit", timeZone:this._hass?.config?.time_zone || undefined
    }).format(new Date(arrival*1000)) : null;
    const status = h?.status;
    const kind = {snow:"Snow", rain:"Rain", mixed:"Mixed precipitation"}[h?.precipitation_type] || "Precipitation";
    const headline = time ? kind + " expected at " + time + " (~" + remaining + " min)" :
      status === "measured_rain" ? "Precipitation detected by station" :
      status === "local_echo_unconfirmed" ? "Radar precipitation nearby · not confirmed at station" :
      status === "arrival_estimate_elapsed" || remaining <= 0 && arrival != null ? "Arrival estimate elapsed · not confirmed" :
      status === "model_rain_possible" ? "Precipitation possible · no reliable arrival time" :
      status === "no_echo_on_trajectory" ? "No precipitation on calculated trajectory" :
      "No reliable arrival estimate";
    this._nowcast.textContent = "Radar nowcast · " + (time || status === "no_echo_on_trajectory" ? "Calculated · " : "") + headline + (time && h?.precipitation_type ? " · type from models" : "") +
      (n.nearest_echo_km == null ? "" : " · nearest precipitation " + n.nearest_echo_km + " km") +
      " · radar " + Math.round(age) + " min old";
  }
  _updateEnvironment() {
    if (!this._environment || !this._hass) return;
    const states = this._hass.states;
    const sources = key => states[this._config[key + "_entity"] || "sensor.weather_intelligence_" + key]?.attributes?.sources || {};
    const valid = v => v != null && v !== "" && Number.isFinite(Number(v));
    const aqi = Object.entries(sources("air_quality_sources")).filter(([id,v]) => /air_quality_index|_aqi$/.test(id) && valid(v.value));
    const uv = states[this._config.uv_entity || "sensor.weather_intelligence_uv_index"];
    const radar = states[this._config.weather_entity || "weather.weather_intelligence"]?.attributes?.radar_nowcast;
    const lightning = Object.entries(sources("lightning_sources")).filter(([id,v]) => /distance/.test(id) && valid(v.value));
    const lines = [];
    for (const [id,v] of aqi) lines.push((states[id]?.attributes?.friendly_name || id) + ": " + v.value);
    lines.push("UV: " + (valid(uv?.state) ? uv.state + (uv.attributes?.freshness === "modeled" ? " (model)" : "") : "—"));
    lines.push("Nearest radar echo: " + (valid(radar?.nearest_echo_km) ? radar.nearest_echo_km + " km" : "—"));
    for (const [id,v] of lightning) lines.push("Last lightning distance: " + v.value + " " + (v.unit || "") + (v.reported ? " · reported " + new Date(v.reported).toLocaleString() : ""));
    this._environment.replaceChildren(...lines.map(line => {const div = document.createElement("div"); div.textContent = line; return div;}));
  }
  getCardSize() { return Math.max(1, this._cards.length); }
  async _build() {
    if (!this._config) return;
    const generation = ++this._generation;
    this._building = true;
    const root = this.shadowRoot;
    root.replaceChildren();
    this._cards = [];
    const style = document.createElement("style");
    style.textContent = ":host{display:block}.stack{display:flex;flex-direction:column;gap:8px} .message{padding:12px;color:var(--secondary-text-color)}";
    root.append(style);
    const stack = document.createElement("div");
    stack.className = "stack";
    root.append(stack);
    const message = document.createElement("ha-card");
    message.className = "message";
    message.textContent = "Waiting for Bubble Card…";
    stack.append(message);
    try {
      await Promise.race([
        customElements.whenDefined("bubble-card"),
        new Promise((_, reject) => setTimeout(() => reject(new Error("Bubble Card is not loaded. Install Bubble Card through HACS and refresh the dashboard.")), 15000))
      ]);
      if (generation !== this._generation) return;
      const config = this._config;
      const id = (key, fallback) => config[key] || fallback;
      const temperature = id("temperature_entity", "sensor.weather_intelligence_temperature");
      const buttons = [
        [id("humidity_entity", "sensor.weather_intelligence_humidity"), "mdi:water-percent"],
        [id("wind_entity", "sensor.weather_intelligence_wind_speed"), "mdi:weather-windy"],
        [id("pressure_entity", "sensor.weather_intelligence_pressure"), "mdi:gauge"],
      ].filter(([entity]) => !this._hass || this._hass.states[entity])
       .map(([entity, icon]) => ({entity, icon, show_state: true}));
      const configs = [{
        type: "custom:bubble-card", card_type: "button", button_type: "state",
        entity: temperature, name: config.name || "Weather Intelligence",
        icon: "mdi:weather-partly-cloudy", sub_button: buttons,
        ...(config.bubble_options || {})
      }];
      const warning = id("warning_entity", "binary_sensor.weather_intelligence_warning");
      if (config.show_warnings !== false && (!this._hass || this._hass.states[warning])) {
        configs.push({type: "custom:bubble-card", card_type: "button", button_type: "state",
          entity: warning, name: "Weather warnings", icon: "mdi:alert",
          show_state: true, tap_action: {action: "more-info"}});
      }
      for (const entity of config.accuracy_entities || []) {
        configs.push({type: "custom:bubble-card", card_type: "button", button_type: "state",
          entity, icon: "mdi:chart-line", show_state: true, tap_action: {action: "more-info"}});
      }
      message.remove();
      if (config.show_logo !== false) {
        const header = document.createElement("div");
        header.style.cssText = "display:flex;align-items:center;gap:12px;padding:8px;font-weight:600";
        const logo = document.createElement("img");
        logo.src = "/weather_intelligence/icon.svg";
        logo.alt = "";
        logo.width = 44; logo.height = 44;
        header.append(logo, document.createTextNode(config.name || "Weather Intelligence"));
        stack.append(header);
      }
      const weather = id("weather_entity", "weather.weather_intelligence");
      if (config.show_forecast !== false && this._hass?.states[weather] && customElements.get("hui-weather-forecast-card")) {
        const forecast = document.createElement("hui-weather-forecast-card");
        forecast.setConfig({type:"weather-forecast", entity:weather, forecast_type:"hourly", show_current:true, show_forecast:true});
        forecast.hass = this._hass;
        stack.append(forecast);
        this._cards.push(forecast);
      }
      this._nowcast = null;
      this._modelcast = null;
      if (config.show_nowcast !== false) {
        this._nowcast = document.createElement("ha-card");
        this._nowcast.className = "message";
        stack.append(this._nowcast);
        this._modelcast = document.createElement("ha-card");
        this._modelcast.className = "message";
        stack.append(this._modelcast);
        this._updateNowcast();
      }
      this._environment = null;
      if (config.show_environment !== false) {
        this._environment = document.createElement("ha-card");
        this._environment.className = "message";
        stack.append(this._environment);
        this._updateEnvironment();
      }
      for (const childConfig of configs) {
        const card = document.createElement("bubble-card");
        card.setConfig(childConfig);
        if (this._hass) card.hass = this._hass;
        stack.append(card);
        this._cards.push(card);
      }
    } catch (error) {
      if (generation === this._generation) {
        stack.replaceChildren(message);
        this._cards = [];
        message.textContent = error.message || String(error);
      }
    } finally {
      if (generation === this._generation) this._building = false;
    }
  }
}
if (!customElements.get("weather-intelligence-card")) {
  customElements.define("weather-intelligence-card", WeatherIntelligenceCard);
  window.customCards = window.customCards || [];
  window.customCards.push({type: "weather-intelligence-card", name: "Weather Intelligence",
    description: "Weather observations and warnings using Bubble Card.", preview: true});
}
