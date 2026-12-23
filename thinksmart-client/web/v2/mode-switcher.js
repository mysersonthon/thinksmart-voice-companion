// Keep each view mounted, including the daily session, while switching modes.
(() => {
  const buttons = Array.from(document.querySelectorAll('.mode-switcher button'));

  // Shared entry point for touch, keyboard and the future voice-command bridge.
  window.switchMode = mode => {
    if (!buttons.some(button => button.dataset.mode === mode)) return false;
    if (document.body.dataset.mode === mode) return true;

    document.body.dataset.mode = mode;
    for (const button of buttons) {
      const active = button.dataset.mode === mode;
      button.setAttribute('aria-pressed', String(active));
      document.getElementById(button.getAttribute('aria-controls')).hidden = !active;
    }
    window.dispatchEvent(new CustomEvent('thinksmart:modechange', { detail: { mode } }));
    return true;
  };

  for (const button of buttons) {
    button.addEventListener('click', () => window.switchMode(button.dataset.mode));
  }
})();
