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
    this._subscribeHourlyForecast();
    this._build();
  }
  set hass(hass) {
    this._hass = hass;
    this._subscribeHourlyForecast();
    for (const card of this._cards) card.hass = hass;
    this._updateNowcast();
    this._updatePrecipitation();
    this._updateEnvironment();
    this._updateWarnings();
    if (this._config && !this._cards.length && !this._building) this._build();
  }
  connectedCallback() {
    this._subscribeHourlyForecast();
  }
  disconnectedCallback() {
    this._stopHourlyForecast();
  }
  _stopHourlyForecast() {
    const subscription = this._hourlySubscription;
    this._hourlySubscription = null;
    this._hourlyForecast = [];
    if (subscription) subscription.promise.then(unsubscribe => unsubscribe()).catch(() => {});
  }
  _subscribeHourlyForecast() {
    const connection = this._hass?.connection;
    const entity = this._config?.weather_entity || "weather.weather_intelligence";
    if (!this.isConnected || !connection || !this._config || this._config.show_precipitation === false) {
      this._stopHourlyForecast();
      return;
    }
    if (this._hourlySubscription?.connection === connection && this._hourlySubscription.entity === entity) return;
    this._stopHourlyForecast();
    const subscription = {connection, entity};
    this._hourlySubscription = subscription;
    subscription.promise = connection.subscribeMessage(({forecast}) => {
      if (this._hourlySubscription !== subscription) return;
      this._hourlyForecast = forecast || [];
      this._updatePrecipitation();
    }, {type: "weather/subscribe_forecast", entity_id: entity, forecast_type: "hourly"});
    subscription.promise.catch(() => {});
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
  _updatePrecipitation() {
    if (!this._precipitation || !this._hass) return;
    const {states, locale, config} = this._hass;
    const weather = states[this._config.weather_entity || "weather.weather_intelligence"];
    const blend = weather?.attributes?.next_hour_blend?.precipitation;
    const nowcast = weather?.attributes?.hybrid_nowcast;
    const counter = states[this._config.rain_total_entity || "sensor.weather_intelligence_rain_total"];
    const rate = states[this._config.rain_rate_entity || "sensor.weather_intelligence_rain_rate"];
    const language = locale?.language || "en";
    const slovak = language.toLowerCase().split("-")[0] === "sk";
    const label = (en, sk) => slovak ? sk : en;
    const amount = new Intl.NumberFormat(language, {maximumFractionDigits: 2});
    const percent = new Intl.NumberFormat(language, {style: "percent", maximumFractionDigits: 1});
    const time = new Intl.DateTimeFormat(language, {
      hour: "2-digit", minute: "2-digit", timeZone: config?.time_zone || undefined
    });
    const {title, forecast, station, summary, progress, weights} = this._precipitation;
    title.textContent = label("Hourly precipitation", "Hodinové zrážky");
    const now = Date.now();
    const firstHour = (this._hourlyForecast || []).find(row =>
      Number.isFinite(row.precipitation) && Date.parse(row.datetime) > now
    );
    const end = Date.parse(firstHour?.datetime);
    const unit = weather?.attributes?.precipitation_unit || "mm";
    forecast.textContent = firstHour && weather?.state !== "unavailable"
      ? `${time.format(end - 3600000)}–${time.format(end)} · ${amount.format(firstHour.precipitation)} ${unit}`
      : label("Hourly forecast unavailable", "Hodinová predpoveď nedostupná");
    const icing = [counter, rate].some(sensor => sensor?.attributes?.quality === "possible_icing");
    const measured = nowcast?.rain_rate_mm_h;
    station.textContent = icing
      ? label("Possible gauge icing · excluded from training", "Možné namŕzanie zrážkomera · mimo tréningu")
      : Number.isFinite(measured)
        ? label("Station", "Stanica") + ` · ${amount.format(measured)} mm/h`
        : label("Station rate unavailable", "Intenzita na stanici nedostupná");
    station.classList.toggle("icing", icing);
    progress.textContent = blend
      ? label(
        `${blend.common_samples ?? 0}/20 shared hours · ${blend.wet_samples ?? 0}/5 wet · ${blend.dry_samples ?? 0}/5 dry`,
        `${blend.common_samples ?? 0}/20 spoločných hodín · ${blend.wet_samples ?? 0}/5 mokrých · ${blend.dry_samples ?? 0}/5 suchých`
      )
      : label("Training data unavailable", "Údaje o tréningu nedostupné");
    summary.textContent = blend?.trained
      ? label("Adaptive weights", "Adaptívne váhy")
      : label("Calibration and source weights", "Kalibrácia a váhy zdrojov");
    const entries = Object.entries(blend?.weights || {});
    const weightLabels = entries.map(([entity, weight]) =>
      `${states[entity]?.attributes?.friendly_name || entity} · ${percent.format(weight)}`
    ).join("  •  ");
    const isCurrentBlend = blend?.precipitation_interval_end * 1000 === end;
    weights.textContent = weightLabels && !isCurrentBlend
      ? label("Last calculated weights", "Posledné vypočítané váhy") + " · " + weightLabels
      : weightLabels;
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
  _updateWarnings() {
    if (!this._warnings || !this._hass) return;
    const entityId = this._config.warning_entity || "binary_sensor.weather_intelligence_warning";
    const entity = this._hass.states[entityId];
    const language = this._hass.locale?.language || "en";
    const slovak = language.toLowerCase().split("-")[0] === "sk";
    const warnings = entity?.state === "on" ? entity.attributes?.warnings || [] : [];
    const signature = JSON.stringify([entity?.state, warnings, language, this._hass.config?.time_zone]);
    if (signature === this._warningSignature) return;
    this._warningSignature = signature;
    const format = new Intl.DateTimeFormat(language, {
      dateStyle: "medium", timeStyle: "short", timeZone: this._hass.config?.time_zone || undefined
    });
    const rows = warnings.length ? warnings.map(warning => {
      const title = warning.event || warning.headline || (slovak ? "Výstraha počasia" : "Weather warning");
      const start = Number.isFinite(warning.onset) ? format.format(warning.onset * 1000) : null;
      const end = Number.isFinite(warning.expires) ? format.format(warning.expires * 1000) : null;
      const validity = start && end ? `${start} – ${end}`
        : start ? `${slovak ? "Od" : "From"} ${start}`
        : end ? `${slovak ? "Do" : "Until"} ${end}` : "";
      return {title, validity};
    }) : [{title: entity?.state === "off"
      ? (slovak ? "Bez výstrah" : "No weather warnings")
      : (slovak ? "Podrobnosti výstrah nedostupné" : "Weather warning details unavailable")}];
    this._warnings.replaceChildren(...rows.map(({title, validity}) => {
      const button = document.createElement("button");
      const name = document.createElement("strong");
      name.textContent = title;
      button.append(name);
      if (validity) {
        const period = document.createElement("span");
        period.textContent = validity;
        button.append(period);
      }
      button.disabled = !entity;
      button.addEventListener("click", () => this.dispatchEvent(new CustomEvent("hass-more-info", {
        detail: {entityId}, bubbles: true, composed: true
      })));
      return button;
    }));
    this._warnings.classList.toggle("active", warnings.length > 0);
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
    style.textContent = `
      :host { display: block; }
      .stack { display: flex; flex-direction: column; gap: 8px; }
      .message { padding: 12px; color: var(--secondary-text-color); }
      .precipitation { display: grid; gap: 6px; padding: 12px; }
      .precipitation-heading { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; }
      .precipitation-heading span { font-variant-numeric: tabular-nums; }
      .precipitation-details { color: var(--secondary-text-color); }
      .precipitation-details summary { cursor: pointer; margin-top: 6px; }
      .precipitation-details div { margin-top: 4px; }
      .weights:empty { display: none; }
      .icing { color: var(--warning-color, var(--primary-text-color)); }
      .warnings button { display: grid; width: 100%; gap: 4px; padding: 12px; text-align: start;
        border: 0; border-radius: inherit; background: transparent; color: var(--primary-text-color);
        font: inherit; cursor: pointer; }
      .warnings button:disabled { cursor: default; }
      .warnings button span { color: var(--secondary-text-color); }
      .warnings.active button strong { color: var(--warning-color, var(--primary-text-color)); }
    `;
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
      this._precipitation = null;
      if (config.show_precipitation !== false) {
        const panel = document.createElement("ha-card");
        panel.className = "precipitation";
        const heading = document.createElement("div");
        heading.className = "precipitation-heading";
        const title = document.createElement("strong");
        const forecast = document.createElement("span");
        heading.append(title, forecast);
        const station = document.createElement("div");
        const details = document.createElement("details");
        details.className = "precipitation-details";
        const summary = document.createElement("summary");
        const progress = document.createElement("div");
        const weights = document.createElement("div");
        weights.className = "weights";
        details.append(summary, progress, weights);
        panel.append(heading, station, details);
        stack.append(panel);
        this._precipitation = {title, forecast, station, summary, progress, weights};
        this._updatePrecipitation();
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
      this._warnings = null;
      this._warningSignature = null;
      if (config.show_warnings !== false) {
        this._warnings = document.createElement("ha-card");
        this._warnings.className = "warnings";
        stack.append(this._warnings);
        this._updateWarnings();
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
