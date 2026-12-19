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
    if (this._config && !this._cards.length && !this._building) this._build();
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
