from __future__ import annotations

import json
import streamlit as st
import streamlit.components.v1 as components


def render_typing_audio(
    *,
    is_dark: bool = True,
    accent_color: str = "#9B7AE8",
    accent_color_2: str = "#55BFD0",
    height: int = 164,
) -> None:
    """
    Render compact typing-sound controls in Lumi's sidebar.
    Audio is synthesized with Web Audio API; no separate sound files are required.
    Only key presses originating from Lumi's chat composer trigger a sound.
    """
    panel_bg = "rgba(24, 21, 39, .36)" if is_dark else "rgba(255, 250, 238, .44)"
    panel_border = "rgba(225, 213, 255, .14)" if is_dark else "rgba(111, 77, 42, .15)"
    text_color = "#F4F0FC" if is_dark else "#3B3028"
    muted_color = "#AAA3BC" if is_dark else "#75665A"
    control_bg = "rgba(255,255,255,.07)" if is_dark else "rgba(255,255,255,.55)"

    html = f"""
    <div id="lumi-typing-audio" style="
      width:100%;box-sizing:border-box;padding:11px 12px;
      border:1px solid {panel_border};border-radius:13px;
      background:{panel_bg};color:{text_color};
      font-family:'Inter','Segoe UI',system-ui,sans-serif;
    ">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px">
        <div>
          <div style="font-size:12px;font-weight:700;letter-spacing:.02em">⌨ Typing sound</div>
          <div id="typing-state" style="font-size:10px;color:{muted_color};margin-top:2px">Mechanical keyboard · ON</div>
        </div>
        <button id="typing-toggle" type="button" aria-pressed="true" style="
          border:1px solid {accent_color};border-radius:999px;padding:5px 10px;
          background:linear-gradient(120deg,{accent_color},{accent_color_2});
          color:white;font-size:10px;font-weight:700;cursor:pointer
        ">ON</button>
      </div>

      <div style="display:grid;grid-template-columns:1fr 78px;gap:8px;align-items:center">
        <select id="typing-profile" aria-label="Keyboard sound profile" style="
          min-width:0;width:100%;padding:6px 8px;border-radius:8px;
          border:1px solid {panel_border};background:{control_bg};color:{text_color};
          font-size:11px;outline:none
        ">
          <option value="Linear">Linear · soft</option>
          <option value="Tactile" selected>Tactile · balanced</option>
          <option value="Clicky">Clicky · crisp</option>
        </select>
        <button id="typing-test" type="button" style="
          padding:6px 8px;border-radius:8px;border:1px solid {panel_border};
          background:{control_bg};color:{text_color};font-size:11px;cursor:pointer
        ">Test key</button>
      </div>

      <div style="display:grid;grid-template-columns:44px 1fr 34px;gap:7px;align-items:center;margin-top:9px">
        <span style="font-size:10px;color:{muted_color}">Volume</span>
        <input id="typing-volume" type="range" min="0" max="100" value="42" style="width:100%;accent-color:{accent_color};cursor:pointer">
        <span id="typing-volume-value" style="font-size:10px;text-align:right;color:{muted_color}">42%</span>
      </div>
    </div>

    <script>
    (() => {{
      const root = document.getElementById("lumi-typing-audio");
      if (!root || root.dataset.ready === "1") return;
      root.dataset.ready = "1";

      const toggle = root.querySelector("#typing-toggle");
      const state = root.querySelector("#typing-state");
      const profile = root.querySelector("#typing-profile");
      const volume = root.querySelector("#typing-volume");
      const volumeValue = root.querySelector("#typing-volume-value");
      const test = root.querySelector("#typing-test");
      const STORE = "lumi_typing_audio_v1";

      let enabled = true;
      let audioContext = null;
      let lastSoundAt = 0;

      try {{
        const saved = JSON.parse(localStorage.getItem(STORE) || "{{}}");
        if (typeof saved.enabled === "boolean") enabled = saved.enabled;
        if (["Linear", "Tactile", "Clicky"].includes(saved.profile)) profile.value = saved.profile;
        if (Number.isFinite(saved.volume)) volume.value = String(Math.max(0, Math.min(100, saved.volume)));
      }} catch (_) {{}}

      function persist() {{
        try {{
          localStorage.setItem(STORE, JSON.stringify({{
            enabled,
            profile: profile.value,
            volume: Number(volume.value)
          }}));
        }} catch (_) {{}}
      }}

      function syncUI() {{
        toggle.textContent = enabled ? "ON" : "OFF";
        toggle.setAttribute("aria-pressed", enabled ? "true" : "false");
        toggle.style.opacity = enabled ? "1" : ".68";
        state.textContent = enabled ? "Mechanical keyboard · ON" : "Mechanical keyboard · OFF";
        volumeValue.textContent = volume.value + "%";
        persist();
      }}

      function getContext() {{
        if (!audioContext) {{
          const AudioCtx = window.AudioContext || window.webkitAudioContext;
          if (!AudioCtx) return null;
          audioContext = new AudioCtx();
        }}
        if (audioContext.state === "suspended") audioContext.resume().catch(() => {{}});
        return audioContext;
      }}

      function playKey(isSpecial = false) {{
        if (!enabled || Number(volume.value) <= 0) return;
        const ctx = getContext();
        if (!ctx) return;

        const nowMs = performance.now();
        if (nowMs - lastSoundAt < 32) return;
        lastSoundAt = nowMs;

        const kind = profile.value;
        const t = ctx.currentTime;
        const gain = ctx.createGain();
        const level = (Number(volume.value) / 100) * (isSpecial ? 0.42 : 0.30);
        gain.gain.setValueAtTime(Math.max(0.0001, level), t);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + (kind === "Clicky" ? 0.045 : 0.060));
        gain.connect(ctx.destination);

        const osc = ctx.createOscillator();
        osc.type = kind === "Linear" ? "sine" : "triangle";
        const base = (kind === "Clicky" ? 260 : kind === "Tactile" ? 190 : 145) + (Math.random() * 24 - 12);
        osc.frequency.setValueAtTime(base, t);
        osc.frequency.exponentialRampToValueAtTime(55, t + 0.05);
        osc.connect(gain);
        osc.start(t);
        osc.stop(t + 0.062);

        const length = Math.max(1, Math.floor(ctx.sampleRate * (kind === "Clicky" ? 0.018 : 0.012)));
        const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
        const samples = buffer.getChannelData(0);
        for (let i = 0; i < length; i++) {{
          samples[i] = (Math.random() * 2 - 1) * Math.exp(-i / (length * 0.28));
        }}
        const noise = ctx.createBufferSource();
        noise.buffer = buffer;
        const filter = ctx.createBiquadFilter();
        filter.type = "bandpass";
        filter.frequency.value = kind === "Clicky" ? 4200 : kind === "Tactile" ? 2600 : 1500;
        filter.Q.value = kind === "Clicky" ? 2.2 : 1.2;
        const noiseGain = ctx.createGain();
        noiseGain.gain.setValueAtTime(level * (kind === "Clicky" ? 0.70 : kind === "Tactile" ? 0.40 : 0.15), t);
        noiseGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.025);
        noise.connect(filter);
        filter.connect(noiseGain);
        noiseGain.connect(ctx.destination);
        noise.start(t);
      }}

      function isLumiComposer(target) {{
        if (!target || !target.closest) return false;
        if (target.closest('[data-testid="stChatInput"]')) return true;
        const placeholder = target.getAttribute && target.getAttribute("placeholder");
        return Boolean(placeholder && placeholder.includes("Message Lumi"));
      }}

      function onKeyDown(event) {{
        if (!enabled || event.repeat || event.isComposing) return;
        if (!isLumiComposer(event.target)) return;
        if (event.ctrlKey || event.altKey || event.metaKey) return;

        const key = event.key;
        if (key && key.length === 1) playKey(false);
        else if (key === "Backspace" || key === "Enter" || key === "Delete") playKey(true);
      }}

      toggle.addEventListener("click", () => {{
        enabled = !enabled;
        syncUI();
      }});
      profile.addEventListener("change", syncUI);
      volume.addEventListener("input", syncUI);
      test.addEventListener("click", () => playKey(true));

      // The component is embedded in an iframe; listen on the parent document
      // so typing in Streamlit's native chat composer is detected.
      let hostDocument = document;
      try {{
        if (window.parent && window.parent.document) hostDocument = window.parent.document;
      }} catch (_) {{}}
      hostDocument.addEventListener("keydown", onKeyDown, true);

      window.addEventListener("beforeunload", () => {{
        hostDocument.removeEventListener("keydown", onKeyDown, true);
        if (audioContext) audioContext.close().catch(() => {{}});
      }});

      syncUI();
    }})();
    </script>
    """
    with st.sidebar:
        st.markdown(
            '<div style="padding:10px 2px 4px;font-size:10px;font-weight:700;'
            'letter-spacing:.13em;opacity:.72">PERSONAL AMBIENCE</div>',
            unsafe_allow_html=True,
        )
        components.html(html, height=height, scrolling=False)
