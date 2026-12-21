// Instrumental variations on Leontovych's Shchedryk (Carol of the Bells).
// All notes are synthesized locally. No recording or remote audio requests.
(() => {
  "use strict";
  const AudioEngine = window.AudioContext || window.webkitAudioContext;
  const button = document.getElementById("music");
  if (!AudioEngine) {
    button.hidden = true;
    return;
  }
  let context,
    master,
    timer,
    next,
    bar = 0,
    enabled = false,
    paused = false;
  const beat = 60 / 138;
  const bass = [40, 38, 36, 35, 40, 43, 36, 35];
  const chords = [
    [52, 55, 59],
    [50, 54, 57],
    [48, 52, 55],
    [47, 51, 54],
    [52, 55, 59],
    [50, 55, 59],
    [48, 52, 55],
    [47, 51, 54],
  ];
  const descant = [83, 81, 79, 78, 76, 79, 81, 78];
  function note(midi, when, length, strength, pad = false) {
    const frequency = 440 * Math.pow(2, (midi - 69) / 12);
    const voice = context.createGain();
    const attack = pad ? 0.23 : 0.009;
    voice.gain.setValueAtTime(0, when);
    voice.gain.linearRampToValueAtTime(strength, when + attack);
    voice.gain.exponentialRampToValueAtTime(0.00005, when + length);
    voice.connect(master);
    const tones = pad
      ? [
          [1, 1],
          [1.005, 0.4],
          [2, 0.12],
        ]
      : [
          [1, 1],
          [2, 0.23],
          [3.01, 0.08],
          [5.39, 0.032],
        ];
    for (const [ratio, volume] of tones) {
      const osc = context.createOscillator();
      const amp = context.createGain();
      osc.frequency.value = frequency * ratio;
      amp.gain.value = volume;
      osc.connect(amp).connect(voice);
      osc.start(when);
      osc.stop(when + length + 0.02);
    }
  }
  function schedule() {
    if (next < context.currentTime) next = context.currentTime + 0.04;
    while (next < context.currentTime + 0.65) {
      const i = bar % 8,
        section = Math.floor(bar / 8);
      const motif = [79, 78, 79, 76];
      const offsets = [0, 1, 1.5, 2];
      if (bar < 46)
        motif.forEach((key, j) => {
          note(
            key - (section === 3 ? 12 : 0),
            next + beat * offsets[j],
            1.23,
            [0.46, 0.27, 0.31, 0.4][j],
          );
        });
      if (bar >= 4 && bar < 47) {
        note(bass[i], next, 2.9, 0.52, true);
        if (section >= 1)
          chords[i].forEach((key, j) =>
            note(key, next + j * 0.018, 2.45, 0.21, true),
          );
        if (section >= 2 && section <= 4) {
          note(descant[i] + (section === 3 ? 0 : 12), next, 2.4, 0.14);
          chords[i].forEach((key, j) =>
            note(key + 12, next + j * beat, 1.6, 0.13),
          );
        }
      }
      if (bar === 46)
        [40, 52, 59, 67, 76, 83].forEach((key, j) =>
          note(key, next + j * 0.066, 2.42, 0.23),
        );
      next += 3 * beat;
      bar = (bar + 1) % 48;
    }
  }
  async function sync() {
    clearInterval(timer);
    button.setAttribute("aria-pressed", String(enabled));
    button.setAttribute(
      "aria-label",
      enabled ? "Musiqani o‘chirish" : "Musiqani yoqish",
    );
    if (!enabled || document.hidden || paused) {
      if (context?.state === "running") await context.suspend();
      return;
    }
    if (!context) {
      context = new AudioEngine();
      master = context.createGain();
      master.gain.value = 0.085;
      master.connect(context.destination);
      next = context.currentTime + 0.06;
    }
    await context.resume();
    if (!enabled || document.hidden || paused) return;
    schedule();
    timer = setInterval(schedule, 220);
  }
  function update() {
    sync().catch(() => {
      enabled = false;
      clearInterval(timer);
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-label", "Musiqani yoqish");
      button.title = "Ovoz ochilmadi. Qayta urinib ko‘ring.";
    });
  }
  button.addEventListener("click", () => {
    enabled = !enabled;
    update();
    try {
      localStorage.setItem("globus:music", enabled ? "on" : "off");
    } catch {}
  });
  try {
    if (localStorage.getItem("globus:music") === "on") {
      document.addEventListener(
        "click",
        (event) => {
          if (!button.contains(event.target)) {
            enabled = true;
            update();
          }
        },
        { capture: true, once: true },
      );
    }
  } catch {}
  document.addEventListener("visibilitychange", update);
  window.addEventListener("pagehide", () => {
    paused = true;
    update();
  });
  window.addEventListener("pageshow", () => {
    paused = false;
    update();
  });
  const app = window.Telegram?.WebApp;
  if (app?.initData && app.isVersionAtLeast?.("8.0")) {
    app.onEvent("deactivated", () => {
      paused = true;
      update();
    });
    app.onEvent("activated", () => {
      paused = false;
      update();
    });
  }
})();
