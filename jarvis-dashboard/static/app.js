"use strict";
const $ = (id) => document.getElementById(id);
let data = {}, audioCtx, analyser, buf, armed = false, speaking = false, busy = false;

/* ---------- rendering ---------- */
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function render() {
  const list = (id, arr, f, empty) => ($(id).innerHTML = (arr && arr.length ? arr.map((x) => `<div class="item">${f(x)}</div>`).join("") : `<small>${empty}</small>`));
  list("cal", data.calendar, (e) => `<b>${esc(e.time)}</b> ${esc(e.title)}<small>${esc(e.where)}</small>`, "आज कोई मीटिंग नहीं");
  list("mail", data.emails, (e) => `<b>${esc(e.from)}</b>: ${esc(e.subject)}<small>${esc(e.summary_hi)}</small>`, "कोई ज़रूरी ईमेल नहीं");
  list("tasks", data.tasks, (t) => esc(t), "कोई काम बाकी नहीं");
}
async function load() {
  // Local server first; on the static online demo fall back to the bundled sample file.
  for (const url of ["/api/updates", "data/updates.json"]) {
    try { const r = await fetch(url); if (r.ok) { data = await r.json(); break; } } catch { /* try next */ }
  }
  render();
}
function say(who, text) {
  const p = document.createElement("p"); p.className = who === "me" ? "me" : "";
  p.textContent = (who === "me" ? "आप: " : "Jarvis: ") + text; $("log").appendChild(p); $("log").scrollTop = 1e9;
}
const setStatus = (t) => ($("status").textContent = t);

/* ---------- Hindi speech out ---------- */
function hindiVoice() {
  const v = speechSynthesis.getVoices();
  return v.find((x) => x.lang.replace("_", "-").toLowerCase() === "hi-in") || v.find((x) => x.lang.toLowerCase().startsWith("hi"));
}
function speak(text) {
  return new Promise((res) => {
    const u = new SpeechSynthesisUtterance(text); u.lang = "hi-IN"; u.rate = 0.95;
    const v = hindiVoice(); if (v) u.voice = v; else setStatus("⚠ इस सिस्टम में हिंदी आवाज़ नहीं मिली");
    u.onend = u.onerror = () => res(); speechSynthesis.speak(u);
  });
}
async function jarvisSay(text) {
  say("j", text); speaking = true; $("reactor").classList.add("hot");
  for (const part of text.split(/(?<=[।.?!])\s+/).filter(Boolean)) await speak(part);
  speaking = false; $("reactor").classList.remove("hot");
}

/* ---------- briefing ---------- */
function briefingParts() {
  const p = [`नमस्ते${data.name ? " " + data.name : ""}! मैं जार्विस हूँ। आपके लिए आज की ज़रूरी अपडेट्स ये हैं।`];
  const c = data.calendar || [], m = data.emails || [], t = data.tasks || [];
  p.push(c.length ? `आज आपकी ${c.length} मीटिंग्स हैं। ` + c.map((e) => `${e.time} बजे ${e.title}`).join(", ") + "।" : "आज आपकी कोई मीटिंग नहीं है।");
  if (m.length) p.push(`${m.length} ज़रूरी ईमेल हैं। ` + m.map((e) => `${e.from} से: ${e.summary_hi || e.subject}`).join("। ") + "।");
  if (t.length) p.push("बाकी काम: " + t.join(", ") + "।");
  return p;
}
async function briefing() {
  if (busy) return; busy = true;
  try {
    await load();
    for (const s of briefingParts()) await jarvisSay(s);
    await jarvisSay("क्या आप मुझसे कुछ पूछना चाहते हैं?");
    await listen();
  } finally { busy = false; setStatus(armed ? "ताली का इंतज़ार…" : "निष्क्रिय"); }
}

/* ---------- Hindi speech in ---------- */
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { setStatus("⚠ इस ब्राउज़र में आवाज़ पहचान नहीं है (Chrome/Edge इस्तेमाल करें)"); return Promise.resolve(); }
  return new Promise((res) => {
    const r = new SR(); r.lang = "hi-IN"; r.interimResults = false; setStatus("🎙 सुन रहा हूँ…");
    r.onresult = async (e) => { const q = e.results[0][0].transcript; await answer(q); };
    r.onend = r.onerror = () => res(); r.start();
  });
}
async function answer(q) {
  if (!q.trim()) return; say("me", q);
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
    if (!r.ok) throw new Error("no server");
    await jarvisSay((await r.json()).answer);
  } catch { await jarvisSay("यह ऑनलाइन डेमो है, यहाँ मैं सवालों के जवाब नहीं दे सकता। आपने कहा: " + q); }
}

/* ---------- clap detection ---------- */
let noise = 0.01, prevPeak = 0, lastClap = 0, firstClap = 0, cooldownUntil = 0;
async function arm() {
  if (armed) return;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    audioCtx = new AudioContext(); await audioCtx.resume();
    analyser = audioCtx.createAnalyser(); analyser.fftSize = 1024; buf = new Float32Array(analyser.fftSize);
    audioCtx.createMediaStreamSource(stream).connect(analyser);
  } catch (e) { setStatus("⚠ माइक्रोफ़ोन की अनुमति चाहिए: " + e.name); return; }
  armed = true; $("arm").textContent = "🎤 चालू है"; setStatus("ताली का इंतज़ार… 👏👏");
  speechSynthesis.getVoices(); setInterval(tick, 10);
}
function tick() {
  analyser.getFloatTimeDomainData(buf);
  let peak = 0, sum = 0; for (const x of buf) { const a = Math.abs(x); if (a > peak) peak = a; sum += x * x; }
  const rms = Math.sqrt(sum / buf.length); $("lvl").style.width = Math.min(100, peak * 100) + "%";
  const now = performance.now();
  if (speaking || busy || now < cooldownUntil) { prevPeak = peak; return; }
  const sens = +$("sens").value;                       // 1 (hard) .. 10 (easy)
  const thr = Math.max(0.5 - sens * 0.04, noise * 8);   // adaptive to room noise
  const isClap = peak > thr && prevPeak <= thr && now - lastClap > 90 && rms > noise * 2;
  if (!isClap) noise = noise * 0.995 + rms * 0.005;
  prevPeak = peak;
  if (!isClap) { if (firstClap && now - firstClap > 900) firstClap = 0; return; }
  const gap = now - firstClap; lastClap = now;
  if (!$("dbl").checked || (firstClap && gap > 120 && gap < 900)) { firstClap = 0; cooldownUntil = now + 3000; $("reactor").classList.add("hot"); briefing(); }
  else firstClap = now;
}

$("arm").onclick = arm; $("brief").onclick = () => { arm(); briefing(); };
$("ask").onclick = () => { if (!busy) { busy = true; listen().finally(() => (busy = false)); } };
$("reload").onclick = load; $("send").onclick = () => { answer($("q").value); $("q").value = ""; };
$("q").onkeydown = (e) => { if (e.key === "Enter") $("send").click(); };
load(); setInterval(load, 300000);
