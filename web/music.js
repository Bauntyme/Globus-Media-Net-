// Qish oqshomi — an original winter waltz for soft keys and bells.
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
  const beat = 60 / 86;
  // Bass, broken triad and melody. Each phrase lasts three beats.
  const phrases = [
    [38, [57, 62, 66], [69, 74, 76, 78]],
    [35, [54, 59, 62], [76, 74, 71]],
    [31, [55, 59, 62], [74, 71, 69, 67]],
    [33, [52, 57, 61], [69, 73, 76]],
    [38, [54, 57, 62], [78, 81, 78, 76]],
    [42, [54, 57, 61], [73, 69]],
    [43, [55, 59, 62], [71, 74, 79, 78]],
    [33, [52, 57, 61], [76, 73]],
    [35, [54, 59, 62], [74, 78, 81]],
    [42, [54, 57, 61], [81, 76, 73]],
    [43, [55, 59, 62], [79, 78, 74, 71]],
    [38, [57, 62, 66], [69, 66]],
    [40, [55, 59, 64], [67, 71, 74, 76]],
    [33, [52, 57, 61], [73, 76, 81, 79]],
    [38, [54, 57, 62], [78, 76, 74]],
    [38, [54, 57, 62], [74]],
  ];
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
          [4.01, 0.021],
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
      const [bass, chord, melody] = phrases[bar % phrases.length];
      const reprise = bar >= phrases.length;
      note(bass, next, 3.6, 0.34, true);
      chord.forEach((key, j) => {
        note(key, next + j * beat, 2.15, 0.18);
        if (reprise) note(key + 12, next + (j + 0.5) * beat, 1.6, 0.075);
      });
      const offsets = melody.length === 4 ? [0, 1, 1.5, 2] : [0, 1, 2];
      melody.forEach((key, j) => {
        note(key, next + beat * offsets[j], 2.2, j === 0 ? 0.34 : 0.25);
        if (reprise && j === 0) note(key + 12, next + 0.045, 2.7, 0.054);
      });
      next += 3 * beat;
      bar = (bar + 1) % (phrases.length * 2);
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
