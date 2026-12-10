"use strict";
// ===================================================================== osnovno
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const S = { ftp: 200, zaslon: "treningi", treningi: [], ured: null, zadnjiId: 0, vzorci: [], vzorciOd: 0,
            voznjaAktivna: false };

async function api(metoda, pot, telo) {
  const r = await fetch(pot, { method: metoda, headers: { "Content-Type": "application/json", "X-Zeton": window.ZETON },
                               body: telo === undefined ? undefined : JSON.stringify(telo) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.napaka || ("Napaka " + r.status));
  return d;
}
function obvesti(besedilo, vrsta = "info") {
  const el = document.createElement("div");
  el.className = "obvestilo " + vrsta; el.textContent = besedilo;
  $("#obvestila").appendChild(el);
  setTimeout(() => el.remove(), vrsta === "napaka" ? 9000 : 5000);
}
async function poskusi(fn) { try { return await fn(); } catch (e) { obvesti(e.message, "napaka"); } }
const cas = s => { s = Math.max(0, Math.round(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const dash = v => (v === null || v === undefined || v === "") ? "—" : v;

// ---- lastna pogovorna okna (WKWebView nima vedno confirm/prompt)
function pogovor(besedilo, privzeto) {
  return new Promise(res => {
    const ozadje = document.createElement("div"); ozadje.className = "modal-ozadje";
    const vnos = privzeto !== undefined;
    ozadje.innerHTML = `<div class="modal kartica"><p>${esc(besedilo)}</p>${vnos ? `<input type="text" value="${esc(privzeto)}">` : ""}
      <div class="vrsta"><button class="gumb glavni" data-m="da">${vnos ? "V redu" : "Da"}</button><button class="gumb" data-m="ne">Prekliči</button></div></div>`;
    document.body.appendChild(ozadje);
    const inp = $("input", ozadje); if (inp) { inp.focus(); inp.select(); }
    const konec = ok => { ozadje.remove(); res(ok ? (vnos ? inp.value : true) : (vnos ? null : false)); };
    $('[data-m="da"]', ozadje).onclick = () => konec(true);
    $('[data-m="ne"]', ozadje).onclick = () => konec(false);
    ozadje.addEventListener("keydown", e => { if (e.key === "Enter") konec(true); if (e.key === "Escape") konec(false); });
  });
}
const potrdi = b => pogovor(b);
const vprasaj = (b, p) => pogovor(b, p ?? "");

// ===================================================================== graf
// cone moči (% FTP): C1 <55 siva, C2 55–75 modra, C3 75–90 rumena, C4 90–105 oranžna, C5 105–120 rdeča, C6 >120 vijolična
const BARVE_CON = ["#8c96a3", "#3b82f6", "#eab308", "#f97316", "#ef4444", "#a855f7"];
function cona(p) { const m = [55, 75, 90, 105, 120]; for (let i = 0; i < m.length; i++) if (p < m[i]) return i; return 5; }
const barvaCone = (w, ftp) => BARVE_CON[cona(w / ftp * 100)];
const BARVA_KAD = "#22d3ee", BARVA_HR = "#ef4444", BARVA_MOC = "#ffffff";
function mocV(segs, t) {
  for (const s of segs) if (t < s.od + s.traj) return { w: s.w1 + (s.w2 - s.w1) * Math.min(1, Math.max(0, (t - s.od) / s.traj)), s };
  return null;
}
// segmenti z upoštevanim odmikom (±W) za trenutni in prihodnje korake
function zOdmikom(segs, odmik, od) {
  if (!odmik) return segs;
  return segs.map(s => (s.ocena || s.od + s.traj <= (od || 0)) ? s
    : { ...s, w1: Math.max(0, s.w1 + odmik), w2: Math.max(0, s.w2 + odmik) });
}
function crta(c, vrednosti, n, skupaj, levo, gw, yfun, barva, sirina) {
  if (!vrednosti || vrednosti.length < 2) return;
  c.strokeStyle = barva; c.lineWidth = sirina; c.lineJoin = "round"; c.beginPath();
  const korak = Math.max(1, Math.floor(n / gw));
  let zacet = false;
  for (let i = 0; i < n; i += korak) {
    let sum = 0, k = 0;
    for (let j = i; j < Math.min(n, i + korak); j++) if (vrednosti[j] != null) { sum += vrednosti[j]; k++; }
    if (!k) { zacet = false; continue; }
    const xx = levo + (i / skupaj) * gw, yy = yfun(sum / k);
    zacet ? c.lineTo(xx, yy) : c.moveTo(xx, yy); zacet = true;
  }
  c.stroke(); c.lineWidth = 1;
}
/* o: mini, marker (s), odmik (W), moc/kad/hr (seznami po sekundah), vidne {moc,kad,hr}, prosta */
function narisiGraf(canvas, segs, ftp, o = {}) {
  const dpr = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
  if (!W || !H) return;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const c = canvas.getContext("2d"); c.scale(dpr, dpr); c.clearRect(0, 0, W, H);
  const vidne = o.vidne || { moc: true, kad: true, hr: true };
  const n = Math.max((o.moc || []).length, (o.kad || []).length, (o.hr || []).length);
  segs = o.prosta ? [] : zOdmikom(segs || [], o.odmik || 0, o.marker);
  let skupaj = segs.length ? segs[segs.length - 1].od + segs[segs.length - 1].traj : 0;
  if (o.prosta) skupaj = Math.max(600, Math.ceil(n * 1.15 / 60) * 60);
  if (!skupaj) { c.fillStyle = "#93a1b0"; c.font = "13px sans-serif"; c.fillText("Dodaj korake …", 12, H / 2); return; }
  const levo = o.mini ? 0 : 38, desno = o.mini || !(o.kad || o.hr) ? 0 : 34, spodaj = o.mini ? 0 : 18;
  const gw = W - levo - desno, gh = H - spodaj - 6;
  let vrh = Math.max(ftp * (o.prosta ? 1.2 : 1.25), ...segs.map(s => Math.max(s.w1, s.w2))) * 1.08;
  if (o.moc && o.moc.length && vidne.moc) vrh = Math.max(vrh, ...o.moc.map(v => (v || 0) * 1.05));
  const y = w => 6 + gh - (w / vrh) * gh;
  // 1) bloki intervalov (barva cone) z majhnim presledkom med koraki
  const vrz = o.mini ? 1 : 2.5;
  for (const s of segs) {
    const x0 = levo + s.od / skupaj * gw, x1 = levo + (s.od + s.traj) / skupaj * gw;
    const a = x0 + (s.od > 0 ? vrz / 2 : 0), b = Math.max(a + 0.6, x1 - vrz / 2);
    const prihodnji = o.marker !== undefined && s.od >= o.marker;
    for (let x = Math.floor(a); x < b; x++) {
      const xs = Math.max(x, a), xe = Math.min(x + 1, b); if (xe <= xs) continue;
      const t = ((xs + xe) / 2 - levo) / gw * skupaj;
      const w = s.w1 + (s.w2 - s.w1) * Math.min(1, Math.max(0, (t - s.od) / s.traj));
      c.fillStyle = barvaCone(w, ftp);
      c.globalAlpha = s.ocena ? 0.4 : (o.marker !== undefined && (prihodnji || t > o.marker) ? 0.5 : 0.85);
      const yy = y(w); c.fillRect(xs, yy, xe - xs + 0.02, 6 + gh - yy);
    }
  }
  c.globalAlpha = 1;
  // FTP črta
  c.strokeStyle = "#ffffff44"; c.setLineDash([4, 4]); c.beginPath(); c.moveTo(levo, y(ftp)); c.lineTo(levo + gw, y(ftp)); c.stroke(); c.setLineDash([]);
  if (!o.mini) {
    c.fillStyle = "#93a1b0"; c.font = "11px sans-serif"; c.textAlign = "right";
    c.fillText("FTP", levo - 4, y(ftp) + 4); c.fillText(Math.round(vrh) + " W", levo - 4, 14); c.fillText("0", levo - 4, 6 + gh);
    c.textAlign = "center";
    const korak = skupaj > 5400 ? 1200 : skupaj > 1800 ? 600 : skupaj > 600 ? 300 : 60;
    for (let t = korak; t < skupaj; t += korak) c.fillText(cas(t), levo + t / skupaj * gw, H - 4);
  }
  // 2) žive črte: srčni utrip (rdeča), kadenca (cyan), moč (bela)
  const KAD_MAX = Math.max(140, ...(o.kad || []).map(v => v || 0)), HR_MIN = 40, HR_MAX = Math.max(200, ...(o.hr || []).map(v => v || 0));
  const yKad = v => 6 + gh - (v / KAD_MAX) * gh, yHr = v => 6 + gh - ((v - HR_MIN) / (HR_MAX - HR_MIN)) * gh;
  if (vidne.hr) crta(c, o.hr, n, skupaj, levo, gw, yHr, BARVA_HR, 1.6);
  if (vidne.kad) crta(c, o.kad, n, skupaj, levo, gw, yKad, BARVA_KAD, 1.6);
  if (vidne.moc) crta(c, o.moc, n, skupaj, levo, gw, y, BARVA_MOC, 1.8);
  if (!o.mini && desno) {
    c.font = "10px sans-serif"; c.textAlign = "left";
    if (vidne.kad) { c.fillStyle = BARVA_KAD; c.fillText(Math.round(KAD_MAX) + " rpm", levo + gw + 3, 14); }
    if (vidne.hr) { c.fillStyle = BARVA_HR; c.fillText(Math.round(HR_MAX) + " /min", levo + gw + 3, 28); }
  }
  if (o.marker !== undefined && !o.prosta) {
    const xx = levo + Math.min(1, o.marker / skupaj) * gw;
    c.strokeStyle = "#ff6b2c"; c.lineWidth = 2; c.beginPath(); c.moveTo(xx, 0); c.lineTo(xx, H - spodaj); c.stroke(); c.lineWidth = 1;
  }
}

// ===================================================================== zasloni
const NASLOVI = { treningi: "Treningi", urejevalnik: "Urejevalnik treninga", voznja: "Vožnja", naprave: "Naprave",
                  voznje: "Vožnje", nastavitve: "Nastavitve" };
function pokazi(z) {
  if (!NASLOVI[z]) z = "treningi";
  S.zaslon = z;
  $$(".zaslon").forEach(el => el.classList.toggle("aktiven", el.id === "s-" + z));
  $$("nav a").forEach(a => a.classList.toggle("aktiven", a.dataset.zaslon === z));
  $("#naslov").textContent = NASLOVI[z];
  if (z === "treningi") naloziTreninge();
  if (z === "voznja") pripraviVoznjo();
  if (z === "voznje") naloziVoznje();
  if (z === "nastavitve") naloziNastavitve();
  if (z === "urejevalnik" && !S.ured) novTrening();
  if (z === "urejevalnik") predogled();
}
window.addEventListener("hashchange", () => pokazi(location.hash.slice(1)));

// ---- FTP
function nastaviFtpPrikaz(f) { S.ftp = f; $("#ftp-vrednost").textContent = Math.round(f); }
let ftpCasovnik;
function spremeniFtp(d) {
  nastaviFtpPrikaz(Math.min(600, Math.max(50, S.ftp + d)));
  clearTimeout(ftpCasovnik);
  ftpCasovnik = setTimeout(() => poskusi(async () => {
    await api("POST", "/api/nastavitve", { ftp: S.ftp });
    if (S.zaslon === "treningi") naloziTreninge();
    if (S.zaslon === "urejevalnik") predogled();
    if (S.zaslon === "voznja") pripraviVoznjo();
  }), 500);
}
$("#ftp-minus").onclick = () => spremeniFtp(-1);
$("#ftp-plus").onclick = () => spremeniFtp(+1);

// ===================================================================== 1) treningi
const ZNACKA_TESTA = { ramp: "Ramp test", "20min": "FTP test 20 min", "8min": "FTP test 8 min" };
function kartaTreninga(t, knjiznica) {
  const k = document.createElement("div"); k.className = "kartica trening-kartica" + (knjiznica ? " knjiznica" : "");
  if (t.napaka) { k.innerHTML = `<h3>${esc(t.id)}</h3><div class="napaka">${esc(t.napaka)}</div>`; return k; }
  k.innerHTML = `<h3>${esc(t.ime)}${t.test ? ` <span class="znacka test">🏁 ${ZNACKA_TESTA[t.test] || "test"}</span>` : ""}</h3>
    <div class="opis">${esc(t.opis)}</div><canvas class="graf"></canvas>
    <div class="metrike"><div>⏱ <b>${cas(t.trajanje)}</b></div><div>IF <b>${t.if.toFixed(2)}</b></div>
    <div>TSS <b>${t.tss}</b></div><div>🔥 <b>${t.kcal}</b> kcal</div></div>
    <div class="vrsta"><button class="gumb glavni" data-a="vozi">🚴 Vozi</button>` +
    (knjiznica ? `<button class="gumb" data-a="vmoje" title="Kopiraj med moje treninge, da ga lahko urejaš">⧉ Kopiraj v moje</button>`
               : `<button class="gumb" data-a="uredi">✏️ Uredi</button><button class="gumb" data-a="kopiraj">⧉ Kopiraj</button>
                  <button class="gumb nevaren" data-a="izbrisi">🗑</button>`) + `</div>`;
  requestAnimationFrame(() => narisiGraf($("canvas", k), t.segmenti, S.ftp, { mini: true }));
  k.querySelector('[data-a="vozi"]').onclick = () => { S.izbranTrening = t.id; location.hash = "voznja"; };
  if (knjiznica) {
    k.querySelector('[data-a="vmoje"]').onclick = () => poskusi(async () => {
      const ime = await vprasaj("Ime treninga med mojimi treningi:", t.ime); if (!ime) return;
      const d = await api("POST", "/api/knjiznica/kopiraj", { id: t.id, ime });
      obvesti("Kopirano med moje treninge.", "uspeh"); naloziTreninge(); urediTrening(d.id);
    });
  } else {
    k.querySelector('[data-a="uredi"]').onclick = () => urediTrening(t.id);
    k.querySelector('[data-a="kopiraj"]').onclick = () => poskusi(async () => {
      const ime = await vprasaj("Ime kopije:", t.ime + " (kopija)"); if (!ime) return;
      await api("POST", `/api/treningi/${t.id}/kopiraj`, { ime }); obvesti("Kopija shranjena.", "uspeh"); naloziTreninge(); });
    k.querySelector('[data-a="izbrisi"]').onclick = () => poskusi(async () => {
      if (!await potrdi(`Izbrišem trening "${t.ime}"?`)) return;
      await api("DELETE", `/api/treningi/${t.id}`); obvesti("Trening izbrisan.", "uspeh"); naloziTreninge(); });
  }
  return k;
}
async function naloziKnjiznico() { const d = await api("GET", "/api/knjiznica"); S.knjiznica = d.kategorije; return d.kategorije; }
async function naloziTreninge() {
  const [moji, kat] = await Promise.all([api("GET", "/api/treningi"), naloziKnjiznico()]);
  S.treningi = moji;
  const el = $("#seznam-treningov"); el.innerHTML = "";
  for (const t of moji) el.appendChild(kartaTreninga(t, false));
  if (!moji.length) el.innerHTML = `<p class="namig">Še nimaš svojih treningov – klikni »+ Nov trening« ali kopiraj enega iz knjižnice spodaj.</p>`;
  if (!S.kategorija || !kat.find(k => k.id === S.kategorija)) S.kategorija = kat[0] && kat[0].id;
  $("#kategorije").innerHTML = kat.map(k => `<button class="zavihek${k.id === S.kategorija ? " aktiven" : ""}" data-kat="${esc(k.id)}">${esc(k.ime)}
    <small>${k.treningi.length}</small></button>`).join("");
  $$("#kategorije [data-kat]").forEach(b => b.onclick = () => { S.kategorija = b.dataset.kat; risiKategorijo(); });
  risiKategorijo();
}
function risiKategorijo() {
  $$("#kategorije [data-kat]").forEach(b => b.classList.toggle("aktiven", b.dataset.kat === S.kategorija));
  const k = (S.knjiznica || []).find(x => x.id === S.kategorija); const el = $("#seznam-knjiznice"); el.innerHTML = "";
  if (!k) return;
  if (k.id === "testi") {
    const p = document.createElement("p"); p.className = "namig sirok";
    p.textContent = "Po koncu testa aplikacija sama izračuna nov FTP in ga lahko z enim klikom shraniš v nastavitve.";
    el.appendChild(p);
  }
  for (const t of k.treningi) el.appendChild(kartaTreninga(t, true));
}
$("#nov-trening").onclick = () => { novTrening(); location.hash = "urejevalnik"; };
$("#prosta-voznja").onclick = () => { S.izbranTrening = "prosto"; location.hash = "voznja"; };

// ===================================================================== 2) urejevalnik
const W = p => Math.round(S.ftp * p / 100) + "W";   // predloge: % FTP → vati (urejevalnik dela samo z vati)
function novTrening() {
  S.ured = { id: null, ime: "", opis: "", koraki: [
    { tip: "rampa", ime: "Ogrevanje", trajanje: 300, od: W(50), do: W(73) },
    { tip: "stalno", trajanje: 1200, moc: W(73) },
    { tip: "rampa", ime: "Ohlajanje", trajanje: 180, od: W(73), do: W(50) }] };
  risiUrejevalnik();
}
async function urediTrening(id) {
  await poskusi(async () => {
    const d = await api("GET", `/api/treningi/${id}`);
    S.ured = { id: d.id, ime: d.ime, opis: d.opis, koraki: d.koraki_ured, test: d.test || "" };
    location.hash = "urejevalnik"; risiUrejevalnik(); predogled();
  });
}
const PREDLOGE = {
  rampa_gor: () => ({ tip: "rampa", ime: "Ogrevanje", trajanje: 300, od: W(50), do: W(75) }),
  rampa_dol: () => ({ tip: "rampa", ime: "Ohlajanje", trajanje: 300, od: W(70), do: W(45) }),
  stalno: () => ({ tip: "stalno", trajanje: 600, moc: W(75) }),
  ponovi: () => ({ tip: "ponovi", krat: 4, koraki: [{ tip: "stalno", ime: "Napor", trajanje: 240, moc: W(105) },
                                                   { tip: "stalno", ime: "Počitek", trajanje: 120, moc: W(50) }] }),
  prosto: () => ({ tip: "prosto", trajanje: 600, naklon: 0 }),
  upor: () => ({ tip: "upor", trajanje: 300, upor: 30 }),
};
$$("[data-dodaj]").forEach(b => b.onclick = () => { S.ured.koraki.push(PREDLOGE[b.dataset.dodaj]()); risiUrejevalnik(); predogled(); });

function vVate(v) {   // "150W", "75%" ali število → vati (število)
  const m = String(v ?? "").match(/^\s*([\d.,]+)\s*(%|w)?/i); if (!m) return NaN;
  const x = parseFloat(m[1].replace(",", ".")); return m[2] === "%" ? Math.round(x * S.ftp / 100) : x; }
function mocPolje(korak, kljuc, oznaka) {
  const w = vVate(korak[kljuc]);
  if (!isNaN(w)) korak[kljuc] = Math.round(w) + "W";
  const wrap = document.createElement("label"); wrap.innerHTML = `${oznaka}<div class="enota-polje"><input type="number" min="0" max="2000" step="1" value="${isNaN(w) ? "" : Math.round(w)}"><span>W</span></div>`;
  const inp = $("input", wrap);
  inp.oninput = () => { korak[kljuc] = inp.value === "" ? "" : inp.value + "W"; predogled(); };
  return wrap;
}
function sekunde(v) {   // trajanje (število sekund ali "5m", "30s", "1h", "10:00") → sekunde
  if (typeof v === "number") return v;
  const s = String(v ?? "").trim().toLowerCase().replace(/\s/g, ""); if (!s) return NaN;
  if (/^\d+(:\d{1,2}){1,2}$/.test(s)) return s.split(":").reduce((a, p) => a * 60 + +p, 0);
  const m = s.match(/^(?:([\d.]+)h)?(?:([\d.]+)(?:min|m))?(?:([\d.]+)(?:sek|sec|s))?$/);
  if (m && (m[1] || m[2] || m[3])) return Math.round((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0));
  return /^[\d.]+$/.test(s) ? Math.round(+s) : NaN; }
function trajanjePolje(korak) {
  const sek = sekunde(korak.trajanje);
  const minute = isNaN(sek) || sek % 60 === 0;
  const wrap = document.createElement("label");
  wrap.innerHTML = `Trajanje<div class="enota-polje"><input type="number" min="1" step="1" value="${isNaN(sek) ? "" : (minute ? sek / 60 : sek)}">
    <select><option value="m">minute</option><option value="s">sekunde</option></select></div>`;
  const [inp, sel] = [$("input", wrap), $("select", wrap)]; sel.value = minute ? "m" : "s";
  const upd = () => { korak.trajanje = inp.value === "" ? "" : Math.round(+inp.value) + sel.value; predogled(); };
  inp.oninput = upd;
  sel.onchange = upd;   // število ostane, spremeni se enota (npr. 30 minut → 30 sekund)
  if (!isNaN(sek)) korak.trajanje = (minute ? sek / 60 + "m" : sek + "s");
  return wrap;
}
function besediloPolje(korak, kljuc, oznaka, cls = "", tip = "text") {
  const l = document.createElement("label"); l.innerHTML = `${oznaka}<input type="${tip}" class="${cls}" value="${esc(korak[kljuc] ?? "")}">`;
  $("input", l).oninput = e => { korak[kljuc] = tip === "number" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value; predogled(); };
  return l;
}
const IMENA_TIPOV = { stalno: "▬ Stalna moč", prosto: "⛰ Prosta vožnja", upor: "⚙ Fiksni upor", ponovi: "🔁 Intervali" };
function kartaKoraka(korak, seznam, i, gnezdeno) {
  const el = document.createElement("div");
  let naslov = IMENA_TIPOV[korak.tip];
  if (korak.tip === "rampa") naslov = vVate(korak.do) >= vVate(korak.od) ? "↗ Rampa gor" : "↘ Rampa dol";
  el.className = "korak" + (korak.tip === "ponovi" ? " ponovi" : "");
  const barva = { stalno: "#3b82f6", rampa: "#22c55e", prosto: "#8c96a3", upor: "#eab308", ponovi: "#ff6b2c" }[korak.tip];
  el.style.borderLeftColor = barva;
  el.innerHTML = `<div class="glava"><span>${i + 1}. ${naslov}</span><span class="orodja">
    <button class="gumb mini" data-o="gor" title="Premakni gor">↑</button><button class="gumb mini" data-o="dol" title="Premakni dol">↓</button>
    <button class="gumb mini" data-o="podvoji" title="Podvoji">⧉</button><button class="gumb mini nevaren" data-o="brisi" title="Izbriši">✕</button></span></div>
    <div class="polja"></div>`;
  const polja = $(".polja", el);
  if (korak.tip === "ponovi") {
    polja.appendChild(besediloPolje(korak, "krat", "Ponovitve", "", "number"));
    polja.appendChild(besediloPolje(korak, "ime", "Ime (neobvezno)", "ime"));
    const notr = document.createElement("div"); notr.className = "notranji";
    korak.koraki.forEach((k, j) => notr.appendChild(kartaKoraka(k, korak.koraki, j, true)));
    const g = document.createElement("div"); g.className = "vrsta";
    g.innerHTML = `<button class="gumb mini">+ Stalna moč</button><button class="gumb mini">+ Rampa</button>`;
    g.children[0].onclick = () => { korak.koraki.push({ tip: "stalno", trajanje: 60, moc: W(50) }); risiUrejevalnik(); predogled(); };
    g.children[1].onclick = () => { korak.koraki.push({ tip: "rampa", trajanje: 120, od: W(60), do: W(90) }); risiUrejevalnik(); predogled(); };
    notr.appendChild(g); el.appendChild(notr);
  } else {
    polja.appendChild(trajanjePolje(korak));
    if (korak.tip === "stalno") polja.appendChild(mocPolje(korak, "moc", "Moč"));
    if (korak.tip === "rampa") { polja.appendChild(mocPolje(korak, "od", "Začetna moč")); polja.appendChild(mocPolje(korak, "do", "Končna moč")); }
    if (korak.tip === "prosto") polja.appendChild(besediloPolje(korak, "naklon", "Naklon %", "", "number"));
    if (korak.tip === "upor") polja.appendChild(besediloPolje(korak, "upor", "Upor %", "", "number"));
    if (korak.tip !== "upor") polja.appendChild(besediloPolje(korak, "kadenca", "Ciljna kadenca (rpm)", "", "number"));
    polja.appendChild(besediloPolje(korak, "ime", "Ime (neobvezno)", "ime"));
  }
  el.querySelector('[data-o="gor"]').onclick = () => { if (i > 0) { [seznam[i - 1], seznam[i]] = [seznam[i], seznam[i - 1]]; risiUrejevalnik(); predogled(); } };
  el.querySelector('[data-o="dol"]').onclick = () => { if (i < seznam.length - 1) { [seznam[i + 1], seznam[i]] = [seznam[i], seznam[i + 1]]; risiUrejevalnik(); predogled(); } };
  el.querySelector('[data-o="podvoji"]').onclick = () => { seznam.splice(i + 1, 0, JSON.parse(JSON.stringify(korak))); risiUrejevalnik(); predogled(); };
  el.querySelector('[data-o="brisi"]').onclick = () => { seznam.splice(i, 1); risiUrejevalnik(); predogled(); };
  return el;
}
function risiUrejevalnik() {
  const u = S.ured; $("#ur-ime").value = u.ime; $("#ur-opis").value = u.opis;
  const el = $("#ur-koraki"); el.innerHTML = "";
  u.koraki.forEach((k, i) => el.appendChild(kartaKoraka(k, u.koraki, i, false)));
  if (!u.koraki.length) el.innerHTML = `<p class="namig">Ni korakov – dodaj jih z gumbi zgoraj.</p>`;
  $("#ur-izbrisi").disabled = $("#ur-kopiraj").disabled = !u.id;
}
$("#ur-ime").oninput = e => { S.ured.ime = e.target.value; };
$("#ur-opis").oninput = e => { S.ured.opis = e.target.value; };
let predogledCas, predogledSt = 0;
function predogled() {
  clearTimeout(predogledCas);
  predogledCas = setTimeout(async () => {
    const st = ++predogledSt;
    try {
      const d = await api("POST", "/api/predogled", { ime: S.ured.ime, koraki: S.ured.koraki, ftp: S.ftp });
      if (st !== predogledSt) return;
      $("#ur-napaka").textContent = "";
      narisiGraf($("#ur-graf"), d.segmenti, S.ftp);
      $("#ur-metrike").innerHTML = `<div>Trajanje <b>${cas(d.trajanje)}</b></div><div>NP <b>${d.np} W</b></div>
        <div>IF <b>${d.if.toFixed(2)}</b></div><div>TSS <b>${d.tss}</b></div><div>Energija <b>${d.kcal} kcal</b></div>`;
      $("#ur-kompaktno").placeholder = d.kompaktno;
    } catch (e) { if (st === predogledSt) $("#ur-napaka").textContent = "⚠ " + e.message; }
  }, 250);
}
$("#ur-uporabi-kompaktno").onclick = () => poskusi(async () => {
  const v = $("#ur-kompaktno").value.trim(); if (!v) return;
  const d = await api("POST", "/api/predogled", { kompaktno: v, ftp: S.ftp });
  S.ured.koraki = d.koraki_ured; $("#ur-kompaktno").value = ""; risiUrejevalnik(); predogled();
});
$("#ur-shrani").onclick = () => poskusi(async () => {
  if (!S.ured.ime.trim()) { $("#ur-ime").focus(); throw new Error("Vpiši ime treninga."); }
  const d = await api("POST", "/api/treningi", { id: S.ured.id, ime: S.ured.ime, opis: S.ured.opis, koraki: S.ured.koraki, test: S.ured.test || "" });
  S.ured.id = d.id; risiUrejevalnik(); obvesti("Trening shranjen.", "uspeh");
});
$("#ur-kopiraj").onclick = () => poskusi(async () => {
  const ime = await vprasaj("Ime kopije:", S.ured.ime + " (kopija)"); if (!ime) return;
  const d = await api("POST", `/api/treningi/${S.ured.id}/kopiraj`, { ime }); obvesti("Kopija shranjena.", "uspeh"); urediTrening(d.id);
});
$("#ur-izbrisi").onclick = () => poskusi(async () => {
  if (!await potrdi(`Izbrišem trening "${S.ured.ime}"?`)) return;
  await api("DELETE", `/api/treningi/${S.ured.id}`); obvesti("Trening izbrisan.", "uspeh"); S.ured = null; location.hash = "treningi";
});
$("#ur-vozi").onclick = () => poskusi(async () => { await $("#ur-shrani").onclick(); if (S.ured.id) { S.izbranTrening = S.ured.id; location.hash = "voznja"; } });
$("#ur-nov").onclick = () => { novTrening(); predogled(); };

// ===================================================================== 3) vožnja
async function pripraviVoznjo() {
  const [moji] = await Promise.all([api("GET", "/api/treningi"), S.knjiznica ? null : naloziKnjiznico()]);
  S.treningi = moji;
  const opcija = t => `<option value="${esc(t.id)}">${esc(t.ime)} – ${cas(t.trajanje)}, TSS ${t.tss}, ${t.kcal} kcal</option>`;
  $("#vz-trening").innerHTML = `<option value="prosto">Prosta vožnja (brez treninga)</option>` +
    `<optgroup label="Moji treningi">${moji.filter(t => !t.napaka).map(opcija).join("")}</optgroup>` +
    (S.knjiznica || []).map(k => `<optgroup label="Knjižnica – ${esc(k.ime)}">${k.treningi.map(opcija).join("")}</optgroup>`).join("");
  if (S.izbranTrening) $("#vz-trening").value = S.izbranTrening;
  risiPredogledVoznje();
}
const vsiTreningi = () => [...(S.treningi || []), ...(S.knjiznica || []).flatMap(k => k.treningi)];
function risiPredogledVoznje() {
  const id = $("#vz-trening").value, t = vsiTreningi().find(x => x.id === id);
  narisiGraf($("#vz-predogled"), t ? t.segmenti : [], S.ftp, { mini: true, prosta: !t });
  $("#vz-opis").textContent = t ? (t.opis || "") : "Prosta vožnja: brez cilja, samo živi podatki (moč, utrip, kadenca, hitrost).";
}
$("#vz-trening").onchange = () => { S.izbranTrening = $("#vz-trening").value; risiPredogledVoznje(); };
$("#vz-zacni").onclick = () => poskusi(async () => {
  $("#vz-zacni").disabled = true; $("#vz-namig").textContent = "Povezujem naprave …";
  try {
    S.vzorci = []; S.vzorciOd = 0;
    await api("POST", "/api/voznja/zacni", { trening: $("#vz-trening").value, sim: $("#vz-sim").checked,
      pospesek: +$("#vz-pospesek").value, brez_hr: $("#vz-brez-hr").checked });
  } finally { $("#vz-zacni").disabled = false; $("#vz-namig").textContent = ""; }
});
const ukaz = u => poskusi(() => api("POST", "/api/voznja/ukaz", { ukaz: u }));
$("#vz-premor").onclick = () => ukaz("premor");
$("#vz-naslednji-gumb").onclick = () => ukaz("naslednji");
$("#vz-plus").onclick = () => ukaz("plus");
$("#vz-minus").onclick = () => ukaz("minus");
$("#vz-takoj").onclick = () => ukaz("zacni_takoj");
$("#vz-preklici").onclick = () => ukaz("konec");
// Konec ne shrani in ne objavi takoj: najprej pokaže izbiro »Zaključi« / »Nadaljuj«
$("#vz-konec").onclick = () => ukaz("konec");
$("#vz-zakljuci").onclick = () => ukaz("zakljuci");
$("#vz-nadaljuj-konec").onclick = () => ukaz("nadaljuj_konec");
$("#vz-mini").onclick = () => poskusi(async () => api("POST", "/api/mini/okno", { vklop: !S.miniOdprto }));
$("#vz-pisk").onchange = () => poskusi(async () => api("POST", "/api/nastavitve", { pisk: $("#vz-pisk").checked }));
function posodobiOrodja(d) {
  const m = d.mini || {};
  S.miniOdprto = !!m.odprto;
  $("#vz-mini").classList.toggle("skrito", !m.na_voljo);
  $("#vz-mini").textContent = m.odprto ? "🪟 Zapri mini okno" : "🪟 Mini okno";
  if (document.activeElement !== $("#vz-pisk")) $("#vz-pisk").checked = !!d.pisk;
}
$("#konec-nova").onclick = () => { S.prikaziKonec = false; S.zadnjaPrikazana = S.zadnja && S.zadnja.datoteka; posodobiVoznjo(null, null); };
$("#vz-sim").onchange = () => { $("#vz-pospesek").disabled = !$("#vz-sim").checked; };
$("#vz-pospesek").disabled = true;

// stikala krivulj (Moč / Kadenca / Srčni utrip)
S.vidne = Object.assign({ moc: true, kad: true, hr: true }, JSON.parse(localStorage.getItem("trenazer.vidne") || "{}"));
function risiStikala() { $$("[data-crta]").forEach(b => b.classList.toggle("aktiven", !!S.vidne[b.dataset.crta])); }
$$("[data-crta]").forEach(b => b.onclick = () => {
  S.vidne[b.dataset.crta] = !S.vidne[b.dataset.crta]; localStorage.setItem("trenazer.vidne", JSON.stringify(S.vidne));
  risiStikala(); if (S.zadnjiV) risiGrafVoznje(S.zadnjiV);
});
risiStikala();

function statistika(vr) {
  const x = vr.filter(v => v != null && v > 0);
  return x.length ? { max: Math.max(...x), avg: Math.round(x.reduce((a, b) => a + b, 0) / x.length) } : { max: null, avg: null };
}
function risiGrafVoznje(v) {
  const moc = S.vzorci.map(x => x[0]), hr = S.vzorci.map(x => x[1]), kad = S.vzorci.map(x => x[2]);
  for (const [k, vr] of [["moc", moc], ["kad", kad], ["hr", hr]]) {
    const st = statistika(vr); $(`#st-${k}-max`).textContent = dash(st.max); $(`#st-${k}-avg`).textContent = dash(st.avg);
  }
  narisiGraf($("#vz-graf"), v.trening.segmenti, S.ftp, { marker: v.opravljeno, odmik: v.odmik_w, moc, kad, hr,
                                                         vidne: S.vidne, prosta: v.prosta });
}
const fmtOdmik = w => (w > 0 ? "+" : w < 0 ? "−" : "±") + Math.abs(w) + " W";
function vrsticaIntervala(i) {
  const kad = i.kadenca != null ? `${i.kadenca}${i.cilj_kadenca ? `<small>/${i.cilj_kadenca}</small>` : ""}` : "—";
  return `<tr><td>${i.st}</td><td>${esc(i.ime)}</td><td>${cas(i.trajanje)}</td>
    <td><b style="color:${i.moc != null ? barvaCone(i.moc, S.ftp) : "inherit"}">${dash(i.moc)}</b>${i.cilj != null ? ` <small>/ ${i.cilj}</small>` : ""} W</td>
    <td>${dash(i.utrip)}</td><td>${kad}</td></tr>`;
}
const GLAVA_INTERVALOV = `<tr><th>#</th><th>Interval</th><th>Čas</th><th>Povp. moč (cilj)</th><th>Utrip</th><th>Kadenca (cilj)</th></tr>`;

function posodobiVoznjo(v, zadnja) {
  const aktivna = v && v.aktivna;
  if (aktivna && !S.voznjaAktivna && S.zaslon !== "voznja") location.hash = "voznja";
  S.voznjaAktivna = !!aktivna;
  if (zadnja && zadnja.datoteka && S.zadnjaPrikazana !== zadnja.datoteka && !aktivna) S.prikaziKonec = true;
  $("#voznja-priprava").classList.toggle("skrito", !!aktivna || !!S.prikaziKonec);
  $("#voznja-poteka").classList.toggle("skrito", !aktivna);
  $("#voznja-konec").classList.toggle("skrito", !(S.prikaziKonec && !aktivna));
  if (aktivna) {
    S.zadnjiV = v;
    const prosta = !!v.prosta, cakanje = !!v.cakanje;
    $("#voznja-poteka").classList.toggle("prosta", prosta);
    // čakanje na začetek (5 s vrtenja)
    $("#vz-cakanje").classList.toggle("skrito", !cakanje);
    if (cakanje) {
      const n = v.zagon_stevec || 0, m = v.zagon_potrebno || 5;
      $("#vz-cakanje-stevec").textContent = n ? `${n} / ${m} s` : "";
      $("#vz-cakanje-pike").innerHTML = Array.from({ length: m }, (_, i) => `<span class="${i < n ? "da" : ""}"></span>`).join("");
    }
    $("#vz-st-koraka").textContent = `${v.idx + 1}/${v.stevilo_korakov}`;
    $("#vz-korak").textContent = prosta ? "Prosta vožnja" : (v.korak || "");
    $("#vz-naslednji").textContent = v.naslednji || "konec";
    // MOČ: številka v barvi cone + oznaka cone; okvir zelen/rdeč glede na ±10 W od cilja
    const cona_ = v.moc != null ? cona(v.moc / S.ftp * 100) : null;
    $("#t-moc").textContent = dash(v.moc);
    $("#t-moc").style.color = cona_ != null ? BARVE_CON[cona_] : "";
    $("#t-cona").textContent = cona_ != null ? `C${cona_ + 1}` : "";
    $("#t-cona").style.background = cona_ != null ? BARVE_CON[cona_] : "transparent";
    const ciljMoc = v.cilj_vrsta === "moc" && !prosta;
    $("#t-cilj").textContent = ciljMoc ? `${Math.round(v.cilj)} W` : v.cilj_vrsta === "naklon" && !prosta ? `naklon ${v.cilj} %`
                             : v.cilj_vrsta === "upor" ? `upor ${v.cilj} %` : "—";
    const kartica = $("#k-moc"); kartica.classList.remove("v-cilju", "izven-cilja");
    if (ciljMoc && v.moc != null && !cakanje) kartica.classList.add(Math.abs(v.moc - v.cilj) <= 10 ? "v-cilju" : "izven-cilja");
    $("#t-cilj-vrsta").classList.toggle("skrito", prosta);
    // KADENCA s ciljno kadenco (±5 rpm)
    $("#t-kad").textContent = dash(v.kadenca);
    const ck = !prosta && v.cilj_kadenca ? v.cilj_kadenca : null;
    $("#t-kad-pod").innerHTML = ck ? `cilj <b>${ck}</b> rpm` : "rpm";
    $("#t-kad").style.color = ck && v.kadenca != null ? (Math.abs(v.kadenca - ck) <= 5 ? "var(--zelena)" : "var(--rdeca)") : "";
    $("#t-hr").textContent = dash(v.utrip);
    $("#t-hr-pod").textContent = v.hr_povezan === false ? "ni povezave" : v.hr_povezan === null ? "brez merilca" : "/min";
    $("#t-hitr").textContent = v.hitrost != null ? v.hitrost.toFixed(1) : "—";
    $("#t-razd").textContent = `km/h · ${v.razdalja.toFixed(2)} km`;
    $("#t-korak-se").textContent = cas(v.trajanje_koraka - v.t_koraka);
    $("#t-korak-bar").style.width = (100 * v.t_koraka / Math.max(1, v.trajanje_koraka)) + "%";
    $("#t-skupaj").textContent = cas(prosta ? v.cas : v.opravljeno);
    $("#t-skupaj-pod").textContent = prosta ? "čas vožnje" : `od ${cas(v.skupno)} · še ${cas(v.skupno - v.opravljeno)}`;
    $("#t-kcal").textContent = v.kcal;
    $("#t-kj").textContent = `kcal · ${Math.round(v.kj)} kJ`;
    $("#t-odmik").textContent = fmtOdmik(v.odmik_w || 0);
    $("#t-odmik").style.color = v.odmik_w > 0 ? "var(--zelena)" : v.odmik_w < 0 ? "var(--rdeca)" : "";
    $("#t-status").textContent = (v.premor ? "⏸ PREMOR · " : "") + (v.trenazer_povezan ? "" : "⚠ trenažer ni povezan · ") + (v.sim ? `simulacija ${v.pospesek}×` : "na vse ciljne moči");
    $("#vz-premor").textContent = v.premor ? "▶ Nadaljuj" : "⏸ Premor";
    risiIzbiroKonca(v);
    risiGrafVoznje(v);
    // pasica zadnjega intervala (~9 s) in seznam zaključenih intervalov
    const zi = v.zadnji_interval;
    if (zi && !prosta && S.pasicaSt !== `${v.zacetek}-${zi.st}`) {
      S.pasicaSt = `${v.zacetek}-${zi.st}`; S.pasicaDo = Date.now() + 9000;
      $("#vz-pasica").innerHTML = `<div class="pasica-naslov">■ ${esc(zi.ime)} · ${cas(zi.trajanje)}</div>
        <div class="pasica-podatki"><div><span>Povp. moč</span><b style="color:${zi.moc != null ? barvaCone(zi.moc, S.ftp) : "inherit"}">${dash(zi.moc)} W</b>${zi.cilj != null ? `<small>cilj ${zi.cilj} W</small>` : ""}</div>
        <div><span>Povp. utrip</span><b>${dash(zi.utrip)}</b><small>/min</small></div>
        <div><span>Povp. kadenca</span><b>${dash(zi.kadenca)}</b><small>${zi.cilj_kadenca ? `cilj ${zi.cilj_kadenca} rpm` : "rpm"}</small></div></div>`;
    }
    $("#vz-pasica").classList.toggle("skrito", !(S.pasicaDo && Date.now() < S.pasicaDo) || prosta);
    const iv = (v.intervali || []).slice().reverse();
    $("#vz-intervali").classList.toggle("skrito", prosta || !iv.length);
    $("#vz-intervali-tabela").innerHTML = GLAVA_INTERVALOV + iv.map(vrsticaIntervala).join("");
  }
  if (S.prikaziKonec && zadnja) {
    if (S.konecDatoteka !== (zadnja.datoteka || zadnja.napaka)) { S.konecDatoteka = zadnja.datoteka || zadnja.napaka; risiKonec(zadnja); }
  }
}
// Zaslon ob koncu treninga (ali po gumbu Konec): Zaključi (shrani) ali Nadaljuj (snemanje teče naprej)
function risiIzbiroKonca(v) {
  const cakaj = !!v.konec_cakanje;
  $("#vz-konec-izbira").classList.toggle("skrito", !cakaj);
  $$(".gumbi-voznje button").forEach(b => { b.disabled = cakaj; });
  if (!cakaj) return;
  $("#vz-konec-naslov").textContent = v.konec_predcasno ? "⏹ Končati vožnjo?" : "🏁 Trening končan";
  $("#vz-konec-namig").textContent = (v.konec_predcasno
    ? "»Zaključi« vožnjo shrani. »Nadaljuj« te vrne v trening, kjer si ostal." 
    : "»Zaključi« vožnjo shrani. »Nadaljuj« snemanje podaljša v prosti vožnji (npr. za ohlajanje).")
    + " Snemanje je za zdaj v premoru.";
  const moc = S.vzorci.map(x => x[0]).filter(x => x != null && x > 0);
  const povp = moc.length ? Math.round(moc.reduce((a, b) => a + b, 0) / moc.length) : null;
  const html = `<div><span class="oznaka">ČAS</span><b>${cas(v.cas)}</b></div><div><span class="oznaka">RAZDALJA</span><b>${(v.razdalja || 0).toFixed(2)} km</b></div>
    <div><span class="oznaka">POVP. MOČ</span><b>${dash(povp)} W</b></div><div><span class="oznaka">ENERGIJA</span><b>${v.kcal} kcal</b></div>`;
  if ($("#vz-konec-podatki").innerHTML !== html) $("#vz-konec-podatki").innerHTML = html;
}
function risiKonec(z) {
  if (z.napaka) { $("#konec-povzetek").innerHTML = `<div class="napaka">${esc(z.napaka)}</div>`; return; }
  const i = z.info;
  $("#konec-povzetek").innerHTML = `<div>Trening<br><b>${esc(z.ime)}</b></div><div>Čas<br><b>${cas(i.cas_s)}</b></div>
    <div>Razdalja<br><b>${((i.razdalja_m || 0) / 1000).toFixed(2)} km</b></div><div>Povp. moč<br><b>${dash(i.povp_moc)} W</b></div>
    <div>NP<br><b>${dash(i.np)} W</b></div><div>IF<br><b>${(i.if || 0).toFixed(2)}</b></div><div>TSS<br><b>${Math.round(i.tss || 0)}</b></div>
    <div>Energija<br><b>${dash(i.kcal)} kcal</b></div><div>Utrip<br><b>${dash(i.povp_hr)} / ${dash(i.max_hr)}</b></div>` +
    (i.odmik_w ? `<div>Odmik moči<br><b>${fmtOdmik(i.odmik_w)}</b></div>` : "");
  const ft = z.ftp_test;
  $("#konec-ftp").classList.toggle("skrito", !ft);
  if (ft) {
    $("#konec-ftp").innerHTML = `<h3>🏁 Rezultat FTP testa</h3>
      <div class="ftp-rezultat"><b>${ft.ftp} W</b><span>${esc(ft.opis)} (${esc(ft.osnova)}: ${ft.osnova_w} W).
      Trenutni FTP: ${Math.round(S.ftp)} W (${ft.ftp >= S.ftp ? "+" : ""}${ft.ftp - Math.round(S.ftp)} W).</span></div>
      <button class="gumb glavni" id="konec-shrani-ftp">Shrani nov FTP v nastavitve</button>`;
    $("#konec-shrani-ftp").onclick = () => poskusi(async () => {
      await api("POST", "/api/nastavitve", { ftp: ft.ftp }); nastaviFtpPrikaz(ft.ftp);
      obvesti(`Nov FTP ${ft.ftp} W je shranjen.`, "uspeh"); $("#konec-shrani-ftp").disabled = true;
      $("#konec-shrani-ftp").textContent = "✓ Shranjeno";
    });
  }
  const iv = z.intervali || [];
  $("#konec-intervali").classList.toggle("skrito", iv.length < 2);
  $("#konec-intervali-tabela").innerHTML = GLAVA_INTERVALOV + iv.map(vrsticaIntervala).join("");
  const df = $("#konec-datoteka");
  if (df) df.textContent = z.datoteka ? (`Datoteka .fit: ${z.datoteka}`) : "";
}

// ===================================================================== 4) naprave
const OPIS_STANJA = { "povezan": "Povezan", "povezujem": "Povezujem …", "obnavljam": "Povezava prekinjena – povezujem znova …",
                      "ni povezan": "Ni povezan", "ni najden": "Ni najden" };
function razredPike(s) { return s === "povezan" ? "povezan" : s === "povezujem" || s === "obnavljam" ? "povezujem" : s === "ni najden" ? "napaka" : "ni"; }
function posodobiNaprave(n) {
  for (const [k, d] of [["tr", n.trenazer], ["hr", n.hr]]) {
    const r = razredPike(d.stanje);
    $("#pika-" + k).className = "pika " + r; $("#nap-pika-" + k).className = "pika velika " + r;
    $("#nap-stanje-" + k).textContent = OPIS_STANJA[d.stanje] || d.stanje;
    $("#mini-" + k).textContent = d.stanje === "povezan" ? (k === "tr" ? (d.moc != null ? d.moc + " W" : "") : (d.utrip ? d.utrip + " /min" : "")) : "";
  }
  const t = n.trenazer, h = n.hr;
  $("#nap-podatki-tr").innerHTML = `${t.ime ? esc(t.ime) + "<br>" : ""}<small>${t.naslov ? "Naslov: " + esc(t.naslov) : "Naslov še ni shranjen"}</small>` +
    (t.stanje === "povezan" ? `<br>Moč <b>${dash(t.moc)}</b> W · Kadenca <b>${dash(t.kadenca)}</b> · <b>${t.hitrost != null ? t.hitrost.toFixed(1) : "—"}</b> km/h` : "");
  $("#nap-podatki-hr").innerHTML = `${h.ime ? esc(h.ime) + "<br>" : ""}<small>${h.naslov ? "Naslov: " + esc(h.naslov) : "Naslov še ni shranjen"}</small>` +
    (h.stanje === "povezan" ? `<br>Utrip <b>${dash(h.utrip)}</b> /min` : "") + (h.uporabi ? "" : "<br><small>(merilec utripa je v nastavitvah izklopljen)</small>");
  $("#nap-isci").disabled = n.iscem; $("#nap-isci").textContent = n.iscem ? "Iščem …" : "🔍 Išči naprave";
  const kljuc = JSON.stringify(n.najdene);
  if (kljuc !== S.najdeneKljuc) {
    S.najdeneKljuc = kljuc;
    $("#nap-najdene").innerHTML = n.najdene.length ? n.najdene.map(d => `<div class="najdena"><div><b>${esc(d.ime)}</b>
      <span class="znacka">${d.trenazer ? "trenažer (FTMS)" : "srčni utrip"}</span><br><small class="namig">${esc(d.naslov)} · signal ${d.rssi} dBm</small></div>
      <button class="gumb glavni" data-povezi="${d.trenazer ? "trenazer" : "hr"}" data-naslov="${esc(d.naslov)}">Poveži</button></div>`).join("")
      : `<p class="namig">Klikni »Išči naprave«.</p>`;
  }
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-povezi],[data-prekini],[data-pozabi]"); if (!b) return;
  poskusi(async () => {
    if (b.dataset.povezi) await api("POST", "/api/naprave/povezi", { vrsta: b.dataset.povezi, naslov: b.dataset.naslov });
    if (b.dataset.prekini) await api("POST", "/api/naprave/prekini", { vrsta: b.dataset.prekini });
    if (b.dataset.pozabi) { await api("POST", "/api/naprave/pozabi", { vrsta: b.dataset.pozabi }); obvesti("Shranjen naslov izbrisan.", "uspeh"); }
  });
});
$("#nap-isci").onclick = () => poskusi(() => api("POST", "/api/naprave/isci"));

// ===================================================================== 5) vožnje
async function naloziVoznje() {
  const vse = await api("GET", "/api/voznje");
  const sim = $("#vo-sim").checked;
  const vr = vse.filter(v => sim || !v.sim);
  $("#vo-tabela").innerHTML = vr.length ? vr.map(v => {
    const p = v.povzetek || {}, dat = (p.zacetek || "").replace("T", " ").slice(0, 16) || v.datoteka.slice(0, 15);
    const zac = p.zacetek ? new Date(p.zacetek).toLocaleString("sl-SI", { dateStyle: "short", timeStyle: "short" }) : dat;
    return `<tr><td>${esc(zac)}</td><td>${esc(v.ime)}${v.sim ? ' <span class="znacka">simulacija</span>' : ""}</td><td>${cas(p.cas_s)}</td>
      <td>${dash(p.povp_moc)} / ${dash(p.np)} W</td><td>${p.tss != null ? Math.round(p.tss) : "—"}</td><td>${dash(p.kcal)}</td>
      <td>${dash(p.povp_hr)}</td></tr>`;
  }).join("") : `<tr><td colspan="7" class="namig">Še ni voženj.</td></tr>`;
}
$("#vo-sim").onchange = naloziVoznje;
$("#vo-mapa").onclick = () => poskusi(async () => { const d = await api("POST", "/api/odpri_mapo"); obvesti("Mapa: " + d.pot); });

// ===================================================================== 6) nastavitve
async function naloziNastavitve() {
  const n = await api("GET", "/api/nastavitve");
  $("#na-ftp").value = n.ftp; $("#na-teza").value = n.teza_kg ?? ""; $("#na-starost").value = n.starost ?? "";
  $("#na-spol").value = n.spol || ""; $("#na-vrsta").value = n.vrsta_aktivnosti; $("#na-uporabi-hr").checked = n.uporabi_hr;
  $("#na-poti").textContent = `Nastavitve: ${n.pot_nastavitev} · Vožnje: ${n.pot_vozenj}`;
}
$("#na-shrani").onclick = () => poskusi(async () => {
  await api("POST", "/api/nastavitve", { ftp: +$("#na-ftp").value, teza_kg: $("#na-teza").value, starost: $("#na-starost").value,
    spol: $("#na-spol").value, vrsta_aktivnosti: $("#na-vrsta").value, uporabi_hr: $("#na-uporabi-hr").checked });
  nastaviFtpPrikaz(+$("#na-ftp").value); obvesti("Nastavitve shranjene.", "uspeh");
});

// ===================================================================== zanka stanja
async function zanka() {
  try {
    const d = await api("GET", `/api/stanje?od=${S.vzorci.length}&sporocila=${S.zadnjiId}`);
    if (Math.round(d.ftp) !== Math.round(S.ftp) && !ftpCasovnik) nastaviFtpPrikaz(d.ftp);
    if (!S.ftpNalozen) { nastaviFtpPrikaz(d.ftp); S.ftpNalozen = true; }
    for (const s of d.sporocila) { S.zadnjiId = Math.max(S.zadnjiId, s.id); if (S.prviKrog) obvesti(s.besedilo, s.vrsta); }
    if (!S.prviKrog) S.zadnjaPrikazana = d.zadnja && d.zadnja.datoteka;
    S.prviKrog = true;
    if (d.voznja) {
      if (d.voznja.zacetek !== S.voznjaZacetek) { S.voznjaZacetek = d.voznja.zacetek; S.vzorci = []; }
      if (d.voznja.od === 0 && S.vzorci.length && d.voznja.vzorci.length < S.vzorci.length) S.vzorci = [];
      if (d.voznja.od === S.vzorci.length) S.vzorci.push(...d.voznja.vzorci);
    }
    S.zadnja = d.zadnja;
    posodobiOrodja(d);
    posodobiNaprave(d.naprave);
    posodobiVoznjo(d.voznja, d.zadnja);
  } catch (e) { /* strežnik se morda še zaganja */ }
  setTimeout(zanka, S.voznjaAktivna ? 500 : 900);
}

window.addEventListener("resize", () => { if (S.zaslon === "urejevalnik") predogled(); });
pokazi(location.hash.slice(1) || "treningi");
zanka();
