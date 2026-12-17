"use strict";
const OWNER = "Omkar";                       // name used in the greeting
const $ = (id) => document.getElementById(id);
let data = {}, ctx, armed = false, speaking = false, busy = false, cooldownUntil = 0, mutedUntil = 0;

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

/* ---------- speech out (English greeting, Hindi updates) ---------- */
function voicesReady() {
  return new Promise((res) => {
    const v = speechSynthesis.getVoices();
    if (v.length) return res(v);
    const t = setTimeout(() => res(speechSynthesis.getVoices()), 1500);
    speechSynthesis.onvoiceschanged = () => { clearTimeout(t); res(speechSynthesis.getVoices()); };
  });
}
async function pickVoice(lang) {
  const v = await voicesReady(), norm = (x) => x.lang.replace("_", "-").toLowerCase(), want = lang.toLowerCase();
  const pre = want.slice(0, 2);
  return v.find((x) => norm(x) === want) || v.find((x) => norm(x).startsWith(pre)) || null;
}
async function speak(text, lang) {
  const voice = await pickVoice(lang);
  if (!voice && lang.startsWith("hi")) setStatus("⚠ इस सिस्टम में हिंदी आवाज़ नहीं मिली");
  return new Promise((res) => {
    const u = new SpeechSynthesisUtterance(text); u.lang = lang; u.rate = 0.95;
    if (voice) u.voice = voice;
    const guard = setTimeout(res, 20000);              // never hang if the browser stalls
    u.onend = u.onerror = () => { clearTimeout(guard); res(); };
    speechSynthesis.speak(u);
  });
}
async function jarvisSay(text, lang = "hi-IN") {
  say("j", text); speaking = true; $("reactor").classList.add("hot");
  for (const part of text.split(/(?<=[।.?!])\s+/).filter(Boolean)) await speak(part, lang);
  speaking = false; mutedUntil = performance.now() + 1200;   // ignore our own voice echo
  $("reactor").classList.remove("hot");
}

/* ---------- briefing ---------- */
function briefingParts() {
  const p = ["आपके लिए आज की ज़रूरी अपडेट्स ये हैं।"];
  const c = data.calendar || [], m = data.emails || [], t = data.tasks || [];
  p.push(c.length ? `आज आपकी ${c.length} मीटिंग्स हैं। ` + c.map((e) => `${e.time} बजे ${e.title}`).join(", ") + "।" : "आज आपकी कोई मीटिंग नहीं है।");
  if (m.length) p.push(`${m.length} ज़रूरी ईमेल हैं। ` + m.map((e) => `${e.from} से: ${e.summary_hi || e.subject}`).join("। ") + "।");
  if (t.length) p.push("बाकी काम: " + t.join(", ") + "।");
  return p;
}
async function readBriefing() {
  for (const s of briefingParts()) await jarvisSay(s, "hi-IN");
}

/* ---------- speech in ---------- */
function listen() {                       // resolves with the transcript ("" if nothing heard)
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { setStatus("⚠ इस ब्राउज़र में आवाज़ पहचान नहीं है (Chrome/Edge इस्तेमाल करें)"); return Promise.resolve(""); }
  return new Promise((res) => {
    let heard = "";
    const r = new SR(); r.lang = "hi-IN"; r.interimResults = false; setStatus("🎙 सुन रहा हूँ… बोलिए");
    r.onresult = (e) => { heard = e.results[0][0].transcript; };
    r.onend = r.onerror = () => res(heard);
    try { r.start(); } catch { res(""); }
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

/* The clap flow: greet first, listen, then act on what you say. */
async function wake(readNow = false) {
  if (busy) return; busy = true; cooldownUntil = performance.now() + 4000;
  try {
    await load();
    if (!readNow) {
      await jarvisSay(`Welcome Mr ${OWNER}, tell me how can I help you today.`, "en-IN");
      const heard = await listen();
      if (heard && !/update|अपडेट|briefing|ब्रीफ|खबर|समाचार|आज/i.test(heard)) { await answer(heard); return; }
      if (heard) say("me", heard);
    }
    await readBriefing();
    await jarvisSay("क्या आप कुछ और पूछना चाहते हैं?");
    const q = await listen(); if (q) await answer(q);
  } finally { busy = false; mutedUntil = performance.now() + 1200; setStatus(armed ? "ताली का इंतज़ार… 👏👏" : "निष्क्रिय"); }
}

/* ---------- clap detection ---------- */
const det = { noise: 0.004, prev: 0, lastClap: 0, first: 0 };
const minAbs = () => 0.16 - (+$("sens").value) * 0.014;        // sensitivity 1..10 -> 0.146 .. 0.02
function thrNow() { return Math.max(minAbs(), det.noise * 5); }

function onBlock(peak) {                                       // ~10 ms of audio per call
  const now = performance.now(), thr = thrNow();
  $("lvl").style.width = Math.min(100, Math.sqrt(peak) * 100) + "%";
  $("thr").style.left = Math.min(100, Math.sqrt(thr) * 100) + "%";
  if (speaking || busy || now < mutedUntil || now < cooldownUntil) { det.prev = peak; return; }
  const loud = peak > thr, onset = det.prev < thr * 0.7;
  det.prev = peak;
  if (!loud) { det.noise = Math.max(0.001, det.noise * 0.995 + peak * 0.005); if (det.first && now - det.first > 1300) det.first = 0; return; }
  if (!onset || now - det.lastClap < 100) return;               // same clap still ringing
  det.lastClap = now;
  const gap = now - det.first;
  $("clap").textContent = "👏 ताली पकड़ी गई";
  setTimeout(() => ($("clap").textContent = ""), 700);
  if (!$("dbl").checked || (det.first && gap > 100 && gap < 1300)) { det.first = 0; wake(); }
  else { det.first = now; setStatus("👏 एक ताली… दूसरी बजाइए"); }
}

async function arm() {
  if (armed) return;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  } catch (e) { setStatus("⚠ माइक्रोफ़ोन की अनुमति चाहिए (" + e.name + ") — ब्राउज़र में 🔒 पर क्लिक करके Allow करें"); return; }
  ctx = new AudioContext(); await ctx.resume();
  const src = ctx.createMediaStreamSource(stream);
  $("dev").textContent = "माइक: " + (stream.getAudioTracks()[0].label || "default");
  try {                                  // runs on the audio thread: not slowed down by background tabs
    const code = "class P extends AudioWorkletProcessor{constructor(){super();this.n=0;this.p=0}process(i){const c=i[0][0];if(c){for(let k=0;k<c.length;k++){const a=Math.abs(c[k]);if(a>this.p)this.p=a}this.n+=c.length;if(this.n>=480){this.port.postMessage(this.p);this.n=0;this.p=0}}return true}}registerProcessor('peak-meter',P)";
    await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "text/javascript" })));
    const node = new AudioWorkletNode(ctx, "peak-meter"), mute = ctx.createGain(); mute.gain.value = 0;
    node.port.onmessage = (e) => onBlock(e.data);
    src.connect(node); node.connect(mute); mute.connect(ctx.destination);
  } catch {                              // older browsers: polling fallback
    const an = ctx.createAnalyser(); an.fftSize = 512; const buf = new Float32Array(an.fftSize); src.connect(an);
    setInterval(() => { an.getFloatTimeDomainData(buf); let p = 0; for (const x of buf) p = Math.max(p, Math.abs(x)); onBlock(p); }, 10);
  }
  armed = true; $("arm").textContent = "🎤 चालू है"; setStatus("ताली का इंतज़ार… 👏👏 (इस टैब को खुला रखें)");
}

$("arm").onclick = arm;
$("brief").onclick = async () => { await arm(); wake(true); };
$("ask").onclick = () => { if (!busy) { busy = true; listen().then(answer).finally(() => (busy = false)); } };
$("reload").onclick = load; $("send").onclick = () => { answer($("q").value); $("q").value = ""; };
$("q").onkeydown = (e) => { if (e.key === "Enter") $("send").click(); };
$("sens").oninput = () => { try { localStorage.setItem("jarvis-sens", $("sens").value); } catch { /* ignore */ } };
try { const s = localStorage.getItem("jarvis-sens"); if (s) $("sens").value = s; } catch { /* ignore */ }
load(); setInterval(load, 300000);
