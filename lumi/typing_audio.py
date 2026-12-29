from __future__ import annotations

import json
import streamlit as st
import streamlit.components.v1 as components


def render_typing_audio(
    *,
    is_dark: bool = True,
    accent_color: str = "#9B7AE8",
    accent_color_2: str = "#55BFD0",
    height: int = 190,
) -> None:
    """Sidebar typing sound controls for Lumi; sound is synthesized in the browser."""
    if is_dark:
        panel_bg = "rgba(22, 19, 39, .72)"
        panel_border = "rgba(207, 190, 255, .24)"
        text_color = "#F7F3FF"
        muted_color = "#C2B9D8"
        control_bg = "#211D35"
        option_bg = "#211D35"
        option_text = "#F7F3FF"
        color_scheme = "dark"
    else:
        panel_bg = "rgba(255, 251, 241, .92)"
        panel_border = "rgba(125, 91, 56, .24)"
        text_color = "#30271F"
        muted_color = "#6F5D4D"
        control_bg = "#FFFDF7"
        option_bg = "#FFFDF7"
        option_text = "#30271F"
        color_scheme = "light"

    html = f"""
    <div id="lumi-typing-audio" style="
      width:100%;box-sizing:border-box;padding:13px 12px 12px;
      border:1px solid {panel_border};border-radius:15px;
      background:{panel_bg};color:{text_color};
      box-shadow:0 8px 22px rgba(0,0,0,.10);
      font-family:'Inter','Segoe UI',system-ui,sans-serif;
    ">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:11px">
        <div style="min-width:0">
          <div style="font-size:12.5px;font-weight:750;letter-spacing:.01em">⌨ Typing sound</div>
          <div id="typing-state" style="font-size:10.5px;color:{muted_color};margin-top:3px">Mechanical keyboard · ON</div>
        </div>
        <button id="typing-toggle" type="button" aria-pressed="true" style="
          min-width:43px;border:1px solid {accent_color};border-radius:999px;
          padding:6px 11px;background:linear-gradient(120deg,{accent_color},{accent_color_2});
          color:#FFFFFF;font-size:10.5px;font-weight:800;letter-spacing:.04em;cursor:pointer;
          box-shadow:0 3px 10px rgba(0,0,0,.15)
        ">ON</button>
      </div>

      <div style="display:grid;grid-template-columns:minmax(0,1fr) 78px;gap:8px;align-items:center">
        <select id="typing-profile" aria-label="Keyboard sound profile" style="
          box-sizing:border-box;min-width:0;width:100%;height:34px;padding:6px 9px;
          border-radius:9px;border:1px solid {panel_border};
          background:{control_bg};color:{text_color};
          color-scheme:{color_scheme};font-size:11.5px;font-weight:650;
          outline:none;cursor:pointer;
        ">
          <option value="Linear" style="background:{option_bg};color:{option_text}">Linear · soft</option>
          <option value="Tactile" selected style="background:{option_bg};color:{option_text}">Tactile · balanced</option>
          <option value="Clicky" style="background:{option_bg};color:{option_text}">Clicky · crisp</option>
        </select>
        <button id="typing-test" type="button" style="
          height:34px;padding:6px 8px;border-radius:9px;
          border:1px solid {panel_border};background:{control_bg};color:{text_color};
          font-size:11px;font-weight:650;cursor:pointer;white-space:nowrap;
        ">Test key</button>
      </div>

      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:13px">
        <span style="font-size:10.5px;font-weight:700;color:{text_color}">Volume</span>
        <span id="typing-volume-value" style="
          min-width:43px;text-align:right;font-size:11px;font-weight:800;
          color:{accent_color_2};font-variant-numeric:tabular-nums
        ">75%</span>
      </div>
      <input id="typing-volume" type="range" min="0" max="150" step="1" value="75"
        aria-label="Typing sound volume" style="
          display:block;width:100%;height:18px;margin:3px 0 0;
          accent-color:{accent_color};cursor:pointer
        ">
      <div style="display:flex;justify-content:space-between;margin-top:1px;
        color:{muted_color};font-size:9px">
        <span>Mute</span><span>Extra loud · 150%</span>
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
      const STORE = "lumi_typing_audio_v2";

      let enabled = true;
      let audioContext = null;
      let master = null;
      let compressor = null;
      let lastSoundAt = 0;

      try {{
        const saved = JSON.parse(localStorage.getItem(STORE) || "{{}}");
        if (typeof saved.enabled === "boolean") enabled = saved.enabled;
        if (["Linear", "Tactile", "Clicky"].includes(saved.profile)) profile.value = saved.profile;
        if (Number.isFinite(saved.volume)) volume.value = String(Math.max(0, Math.min(150, saved.volume)));
      }} catch (_) {{}}

      function persist() {{
        try {{
          localStorage.setItem(STORE, JSON.stringify({{
            enabled, profile: profile.value, volume: Number(volume.value)
          }}));
        }} catch (_) {{}}
      }}

      function syncUI() {{
        toggle.textContent = enabled ? "ON" : "OFF";
        toggle.setAttribute("aria-pressed", enabled ? "true" : "false");
        toggle.style.opacity = enabled ? "1" : ".62";
        state.textContent = enabled ? "Mechanical keyboard · ON" : "Mechanical keyboard · OFF";
        volumeValue.textContent = volume.value + "%";
        persist();
      }}

      function getContext() {{
        if (!audioContext) {{
          const AudioCtx = window.AudioContext || window.webkitAudioContext;
          if (!AudioCtx) return null;
          audioContext = new AudioCtx();

          // A compressor keeps the louder 150% setting punchy without harsh clipping.
          compressor = audioContext.createDynamicsCompressor();
          compressor.threshold.value = -14;
          compressor.knee.value = 18;
          compressor.ratio.value = 5;
          compressor.attack.value = 0.003;
          compressor.release.value = 0.13;

          master = audioContext.createGain();
          master.gain.value = 0.95;
          master.connect(compressor);
          compressor.connect(audioContext.destination);
        }}
        if (audioContext.state === "suspended") audioContext.resume().catch(() => {{}});
        return audioContext;
      }}

      function playKey(isSpecial = false) {{
        if (!enabled || Number(volume.value) <= 0) return;
        const ctx = getContext();
        if (!ctx || !master) return;

        const nowMs = performance.now();
        if (nowMs - lastSoundAt < 30) return;
        lastSoundAt = nowMs;

        const kind = profile.value;
        const t = ctx.currentTime;
        // Range is 0–150%; 100% is already noticeably louder than the previous build.
        const strength = Math.min(1.35, Number(volume.value) / 100);
        const bodyLevel = Math.min(0.88, (kind === "Clicky" ? 0.48 : 0.56) * strength * (isSpecial ? 1.12 : 1));
        const bodyGain = ctx.createGain();
        bodyGain.gain.setValueAtTime(Math.max(0.0001, bodyLevel), t);
        bodyGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.055);
        bodyGain.connect(master);

        const osc = ctx.createOscillator();
        osc.type = kind === "Linear" ? "sine" : "triangle";
        const base = (kind === "Clicky" ? 285 : kind === "Tactile" ? 205 : 155) + (Math.random() * 26 - 13);
        osc.frequency.setValueAtTime(base, t);
        osc.frequency.exponentialRampToValueAtTime(52, t + 0.048);
        osc.connect(bodyGain);
        osc.start(t);
        osc.stop(t + 0.06);

        const length = Math.max(1, Math.floor(ctx.sampleRate * (kind === "Clicky" ? 0.022 : 0.014)));
        const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
        const samples = buffer.getChannelData(0);
        for (let i = 0; i < length; i++) {{
          samples[i] = (Math.random() * 2 - 1) * Math.exp(-i / (length * 0.30));
        }}

        const noise = ctx.createBufferSource();
        noise.buffer = buffer;
        const filter = ctx.createBiquadFilter();
        filter.type = "bandpass";
        filter.frequency.value = kind === "Clicky" ? 4400 : kind === "Tactile" ? 2700 : 1550;
        filter.Q.value = kind === "Clicky" ? 2.3 : 1.25;

        const noiseGain = ctx.createGain();
        const noiseLevel = (kind === "Clicky" ? 0.48 : kind === "Tactile" ? 0.34 : 0.18) * strength;
        noiseGain.gain.setValueAtTime(Math.max(0.0001, noiseLevel), t);
        noiseGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.026);
        noise.connect(filter);
        filter.connect(noiseGain);
        noiseGain.connect(master);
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

      toggle.addEventListener("click", () => {{ enabled = !enabled; syncUI(); }});
      profile.addEventListener("change", syncUI);
      volume.addEventListener("input", syncUI);
      test.addEventListener("click", () => playKey(true));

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
            '<div style="padding:12px 2px 6px;font-size:10px;font-weight:800;'
            'letter-spacing:.14em;opacity:.82">PERSONAL AMBIENCE</div>',
            unsafe_allow_html=True,
        )
        components.html(html, height=height, scrolling=False)
