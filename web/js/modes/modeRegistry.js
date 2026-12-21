/**
 * Extensible Reading Mode Registry.
 * To add a new reading mode later, implement { id, label, icon, mount, render, unmount }
 * and register it via modeRegistry.register(mode).
 */
class ModeRegistry {
  constructor() {
    this.modes = new Map();
  }

  register(mode) {
    this.modes.set(mode.id, mode);
    return this;
  }

  get(id) {
    return this.modes.get(id);
  }

  list() {
    return Array.from(this.modes.values());
  }
}

export const modeRegistry = new ModeRegistry();
