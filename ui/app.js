"use strict";
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const KIS = ["claude", "chatgpt", "deepseek"];
let status, runde, summe = 0, laeuft = false;

// Modellausgaben werden nur als Text eingesetzt, nie als HTML.
function inline(ziel, text) {
  for (const t of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/)) {
    if (t.length > 2 && t[0] === "`" && t.endsWith("`")) ziel.append(el("code", "", t.slice(1, -1)));
    else if (t.length > 4 && t.startsWith("**") && t.endsWith("**")) ziel.append(el("strong", "", t.slice(2, -2)));
    else ziel.append(t);
  }
  return ziel;
}
function markdown(ziel, text) {
  ziel.replaceChildren();
  let absatz = null, liste = null, code = null, m;
  for (const z of text.split("\n")) {
    if (/^\s*```/.test(z)) {
      if (code) code = null; else { const p = el("pre"); code = el("code"); p.append(code); ziel.append(p); }
      absatz = liste = null; continue;
    }
    if (code) { code.append(z + "\n"); continue; }
    if (!z.trim()) { absatz = null; continue; }
    if ((m = z.match(/^#{1,6}\s+(.*)/))) { ziel.append(inline(el("h4"), m[1])); absatz = liste = null; continue; }
    if ((m = z.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)/))) {
      const art = m[1] ? "UL" : "OL";
      if (!liste || liste.tagName !== art) { liste = el(art); if (m[2]) liste.start = +m[2]; ziel.append(liste); }
      liste.append(inline(el("li"), m[3])); absatz = null; continue;
    }
    if (absatz) absatz.append(document.createElement("br"));
    else { absatz = el("p"); ziel.append(absatz); liste = null; }
    inline(absatz, z);
  }
}
const euro = x => x.toLocaleString("de-DE", { minimumFractionDigits: 4, maximumFractionDigits: 4 }) + " €";
const dollar = x => x.toLocaleString("de-DE", { minimumFractionDigits: 4, maximumFractionDigits: 4 }) + " $";
const zahl = (x, n = 0) => x.toLocaleString("de-DE", { minimumFractionDigits: n, maximumFractionDigits: n });
function messwerte(e) {
  const ca = e.geschaetzt ? "ca. " : "", s = el("span", "kosten",
    `${e.abo ? "Abo anteilig " : ""}${ca}${euro(e.kosten)}, ${ca}${zahl(e.eingabe + e.ausgabe)} Tokens, ${zahl(e.sekunden, 1)} s`);
  s.title = `Gelesen: ${zahl(e.eingabe)} Tokens, davon ${zahl(e.cache)} aus dem Cache\nGeschrieben (samt Nachdenken): ${zahl(e.ausgabe)} Tokens`;
  return s;
}
function buche(x) { summe += x; $("summe").textContent = euro(summe); }

async function lade() {
  status = await pywebview.api.status();
  $("demo").hidden = !status.demo;
  $("hinweis").textContent = status.profil.hinweis; $("b-ich").textContent = status.profil.name || "Profil";
  $("koepfe").replaceChildren(...KIS.map(k => {
    const an = status.aktiv.includes(k), d = el("div", an ? "" : "aus");
    d.append(el("b", "", status.kis[k].name), el("small", "", !an ? "kein Zugang" : status.demo ? "Demo" : status.kis[k].modell + (status.abo.includes(k) ? ", über dein Konto" : "")));
    return d;
  }));
}
function setzeLauf(an) { laeuft = an; $("senden").hidden = an; $("stopp").hidden = !an; $("stopp").disabled = false;
  document.querySelectorAll(".nachfragen, .original button, .zusammen").forEach(b => b.disabled = an); }

// Anhänge: Python liest sie nur ein. Verschickt werden sie erst mit der Frage.
let anhaenge = [], ordner = null;
const b64 = blob => new Promise((ok, nein) => { const r = new FileReader(); r.onload = () => ok(r.result.slice(r.result.indexOf(",") + 1)); r.onerror = nein; r.readAsDataURL(blob); });
async function alsBild(datei) {
  // Neu zeichnen verkleinert große Fotos und entfernt versteckte Angaben wie den Aufnahmeort.
  const b = await createImageBitmap(datei), f = Math.min(1, 2000 / Math.max(b.width, b.height)), c = el("canvas");
  c.width = Math.max(1, Math.round(b.width * f)); c.height = Math.max(1, Math.round(b.height * f));
  c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
  const png = await new Promise(r => c.toBlob(r, "image/png"));
  if (png.size < 1.5e6) return png;
  const x = c.getContext("2d"); x.globalCompositeOperation = "destination-over"; x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height);
  return new Promise(r => c.toBlob(r, "image/jpeg", .88));
}
function zeigeAnhaenge(fehler) {
  $("anhaenge").replaceChildren(...anhaenge.map(a => {
    const s = marke(a), x = el("button", "", "×"); x.type = "button"; x.setAttribute("aria-label", `${a.name} entfernen`);
    x.onclick = async () => { await pywebview.api.entfernen(a.id); anhaenge = anhaenge.filter(y => y !== a); zeigeAnhaenge(); };
    s.append(x); return s;
  }), ...(ordner ? [ordnerMarke()] : []), ...(fehler ? [el("p", "fehler", fehler)] : []));
}
function ordnerMarke() {
  const s = marke({ name: `Ordner ${ordner.name}`, info: `${ordner.anzahl} Dateien, KIs dürfen lesen` }), x = el("button", "", "×"); x.type = "button";
  x.setAttribute("aria-label", "Ordner schließen"); w = el("button", "", `Wissen (${ordner.wissen})`);
  w.type = "button"; w.id = "b-wissen"; w.title = "Wissensgraph dieses Ordners ansehen und zusammenführen"; w.onclick = oeffneWissen;
  x.onclick = async () => { await pywebview.api.ordner_schliessen(); ordner = null; zeigeAnhaenge(); };
  s.append(w, x); return s;
}
// ---------- Wissensgraph des Ordners ----------
function zeichneNetz(fakten, waehle, gewaehlt, kraft = {}) {
  const grad = {}; for (const f of fakten) for (const n of [f.von, f.nach]) grad[n] = (grad[n] || 0) + 1;
  const namen = Object.keys(grad).sort((a, b) => grad[b] - grad[a]).slice(0, 36), B = 860, H = Math.max(260, Math.min(620, 150 + namen.length * 14));
  const dateien = new Set(fakten.filter(f => f.dateien).flatMap(f => [f.von, f.nach]).concat(fakten.flatMap(f => f.quellen)));
  // Einfache Kräfte: Verbundenes zieht sich an, alles andere stößt sich ab. Start im Kreis, daher immer gleich.
  const k = namen.map((n, i) => ({ n, x: B / 2 + Math.cos(i * 2.4) * (40 + i * 9), y: H / 2 + Math.sin(i * 2.4) * (20 + i * 6), t: kurz(n.split("/").pop(), 24) }));
  for (const p of k) p.b = 16 + p.t.length * 6.6;
  const nach = Object.fromEntries(k.map(p => [p.n, p])), kanten = fakten.filter(f => nach[f.von] && nach[f.nach]);
  for (let r = 0; r < 260; r++) {
    const s = 1 - r / 260;
    for (const a of k) for (const b of k) if (a !== b) {
      const dx = a.x - b.x || .1, dy = a.y - b.y || .1, d = Math.hypot(dx, dy * 2);
      const f = Math.min(12, 9000 / (d * d)) * s; a.x += dx / d * f; a.y += dy / d * f * 1.4;
      if (Math.abs(dx) < (a.b + b.b) / 2 + 6 && Math.abs(dy) < 30) a.y += Math.sign(dy) * 2;
    }
    for (const f of kanten) { const a = nach[f.von], b = nach[f.nach], dx = b.x - a.x, dy = b.y - a.y, z = .02 * s; a.x += dx * z; b.x -= dx * z; a.y += dy * z; b.y -= dy * z; }
    if (r > 130) for (let i = 0; i < k.length; i++) for (let j = i + 1; j < k.length; j++) {  // Überlappungen auflösen, der wichtigste Knoten bleibt stehen
      const a = k[i], b = k[j], dx = b.x - a.x, dy = b.y - a.y, ux = (a.b + b.b) / 2 + 10 - Math.abs(dx), uy = 34 - Math.abs(dy);
      if (ux > 0 && uy > 0) { const t = i ? .5 : 1; if (ux < uy) { const v = ux * (dx < 0 ? -1 : 1); b.x += v * t; a.x -= v * (1 - t); } else { const v = uy * (dy < 0 ? -1 : 1); b.y += v * t; a.y -= v * (1 - t); } }
    }
    for (const p of k) { p.x = Math.max(p.b / 2 + 2, Math.min(B - p.b / 2 - 2, p.x)); p.y = Math.max(15, Math.min(H - 15, p.y)); }
  }
  const oben = Math.min(...k.map(p => p.y)) - 18, unten = Math.max(...k.map(p => p.y)) + 18;
  const bild = svg("svg", { id: "netz", viewBox: `0 ${oben} ${B} ${unten - oben}`, role: "group", "aria-label": "Wissensgraph" }), nah = new Set([gewaehlt]);
  for (const f of kanten) if (f.von === gewaehlt || f.nach === gewaehlt) { nah.add(f.von); nah.add(f.nach); }
  for (const f of kanten) {
    const a = nach[f.von], b = nach[f.nach], an = f.von === gewaehlt || f.nach === gewaehlt;
    const l = svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: !gewaehlt ? "" : an ? "an" : "blass" }); l.append(svg("title", {}, `${f.von} ${f.art} ${f.nach}`)); bild.append(l);
  }
  for (const p of k) {
    const g = svg("g", { tabindex: 0, role: "button", "aria-pressed": String(p.n === gewaehlt), "aria-label": p.n, class: (dateien.has(p.n) ? "" : "begriff") + (gewaehlt && !nah.has(p.n) ? " blass" : "") });
    if (p.n in kraft && !gewaehlt) g.setAttribute("opacity", Math.max(.35, kraft[p.n]));
    g.append(svg("rect", { x: p.x - p.b / 2, y: p.y - 12, width: p.b, height: 24, rx: dateien.has(p.n) ? 4 : 12 }), svg("text", { x: p.x, y: p.y + 4, "text-anchor": "middle" }, p.t), svg("title", {}, p.n));
    g.onclick = () => waehle(p.n === gewaehlt ? null : p.n);
    g.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); g.onclick(); } };
    bild.append(g);
  }
  return [bild, Object.keys(grad).length - namen.length];
}
async function zeigeWissen(gewaehlt = null) {
  const w = await pywebview.api.wissen(); if (!w) return;
  if (ordner) { ordner.wissen = w.fakten.length; $("b-wissen").textContent = `Wissen (${ordner.wissen})`; }
  $("wissen-sammeln").checked = w.sammeln; $("wissen-zurueck").hidden = !w.zurueck;
  if (w.hinweis) { $("wissen-meldung").className = "fehler"; $("wissen-meldung").textContent = w.hinweis; }
  if (!w.fakten.length) { $("wissen").replaceChildren(el("p", "", "Noch leer. Stell eine Frage zu den Dateien, dann merken sich die KIs die Zusammenhänge.")); return; }
  const [bild, mehr] = zeichneNetz(w.fakten, zeigeWissen, gewaehlt);
  const liste = w.fakten.filter(f => !gewaehlt || f.von === gewaehlt || f.nach === gewaehlt).sort((a, b) => a.dateien - b.dateien), sicht = liste.slice(0, 150);
  const t = tabelle(["Verbindung", "Quelle", "Von", ""], sicht.map(f => [`${f.von} ${f.art} ${f.nach}`, f.quellen.join(", ") + (f.veraltet ? " (seither geändert)" : ""), f.ki.join(", "), ""]));
  sicht.forEach((f, i) => {
    const z = t.rows[i + 1], b = el("button", "", "×"); if (f.veraltet) z.className = "weg";
    if (f.dateien) return;  // findet die App beim nächsten Öffnen ohnehin wieder
    b.type = "button"; b.setAttribute("aria-label", `Entfernen: ${f.von} ${f.art} ${f.nach}`);
    b.onclick = async () => { await pywebview.api.wissen_entfernen(f.von, f.art, f.nach); zeigeWissen(gewaehlt); };
    z.lastElementChild.append(b);
  });
  $("wissen").replaceChildren(...(w.dabei.length ? [el("p", "", `Zusammengeführt mit: ${w.dabei.join(", ")}`)] : []), bild,
    el("p", "meldung", "Eckig: Dateien. Rund: Begriffe." + (mehr > 0 ? ` ${mehr} weitere Knoten stehen nur in der Liste.` : "")), t,
    ...(liste.length > sicht.length ? [el("p", "meldung", `Und ${liste.length - sicht.length} weitere Verbindungen.`)] : []));
}
// ---------- Wissen über den Menschen ----------
const vorTagen = t => t === 0 ? "heute" : t === 1 ? "gestern" : `vor ${t} Tagen`;
async function zeigeUeber(gewaehlt = null) {
  const w = await pywebview.api.ich(), name = t => t === "Mensch" ? w.name : t, satz = f => `${f.von === "Mensch" && w.name === "Du" ? "Du:" : name(f.von)} ${f.art} ${f.nach}`;
  $("ueber-an").checked = w.an; $("ueber-leeren").hidden = !w.fakten.length; if (w.hinweis) $("ueber-meldung").textContent = w.hinweis;
  if (!w.fakten.length) { $("ueber").replaceChildren(el("p", "", "Noch leer. Stell eine Frage oder trag selbst etwas ein.")); return; }
  // Themen hängen im Bild an ihrem Bereich, damit es übersichtlich bleibt.
  const kanten = new Map(), kraft = {}, dazu = (von, art, nach) => kanten.set(`${von}|${nach}`, { von, art, nach, quellen: [], dateien: false });
  for (const f of w.fakten) if (f.stand !== "vorbei") {
    if (f.thema && f.bereich && f.bereich !== f.nach) { dazu(w.name, "fragt zu", f.bereich); dazu(f.bereich, "Thema", f.nach); kraft[f.bereich] = Math.max(kraft[f.bereich] || 0, f.staerke); }
    else dazu(name(f.von), f.art, f.nach);
    kraft[f.nach] = Math.max(kraft[f.nach] || 0, f.staerke);
  }
  const teile = [];
  if (kanten.size) {
    const [bild, mehr] = zeichneNetz([...kanten.values()], zeigeUeber, gewaehlt, kraft);
    teile.push(bild, el("p", "meldung", "Je blasser, desto länger nicht erwähnt." + (mehr > 0 ? ` ${mehr} weitere stehen nur in der Liste.` : "")));
  }
  const aktion = async (was, ...a) => { $("ueber-meldung").textContent = (await pywebview.api.ich_aendern(was, ...a)).fehler || ""; await zeigeUeber(gewaehlt); };
  for (const [stand, titel] of [["aktuell", "Aktuell"], ["verblasst", "Verblasst. Stimmt das noch?"], ["vorbei", "Nicht mehr aktuell, geht nicht an die KIs"]]) {
    const liste = w.fakten.filter(f => f.stand === stand && (!gewaehlt || [name(f.von), f.nach, f.bereich].includes(gewaehlt))); if (!liste.length) continue;
    const t = tabelle(["Angabe", "Zuletzt", "Quelle", ""], liste.slice(0, 150).map(f => [satz(f), `${vorTagen(f.tage)}, ${f.zahl}-mal`, f.quelle, ""]));
    liste.slice(0, 150).forEach((f, i) => {
      const z = t.rows[i + 1], text = satz(f), x = el("button", "", "×"); if (stand !== "aktuell") z.className = "weg";
      if (stand !== "aktuell") { const b = el("button", "", "Stimmt noch"); b.type = "button"; b.setAttribute("aria-label", `Stimmt noch: ${text}`); b.onclick = () => aktion("bestaetige", f.von, f.art, f.nach); z.lastElementChild.append(b); }
      x.type = "button"; x.setAttribute("aria-label", `Vergessen: ${text}`); x.title = "Vergessen"; x.onclick = () => aktion("entferne", f.von, f.art, f.nach); z.lastElementChild.append(x);
    });
    teile.push(el("h3", "", titel), t);
  }
  $("ueber").replaceChildren(...teile);
}
$("b-ueber").onclick = async () => { $("ueber-meldung").textContent = ""; await zeigeUeber(); $("d-ueber").showModal(); };
$("ueber-dazu").onclick = async () => {
  const r = await pywebview.api.ich_aendern("eintragen", $("ueber-text").value); $("ueber-meldung").textContent = r.fehler || "";
  if (!r.fehler) $("ueber-text").value = ""; await zeigeUeber();
};
$("ueber-text").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("ueber-dazu").click(); } };
$("ueber-an").onchange = async e => { $("ueber-meldung").textContent = (await pywebview.api.ich_aendern("schalte", e.target.checked)).fehler || ""; await zeigeUeber(); };
let vergiss = 0;  // Zweiter Klick bestätigt
$("ueber-leeren").onclick = async () => {
  if (Date.now() - vergiss > 5000) { vergiss = Date.now(); $("ueber-meldung").textContent = "Das lässt sich nicht rückgängig machen. Klick noch einmal, um alles zu vergessen."; return; }
  vergiss = 0; $("ueber-meldung").textContent = (await pywebview.api.ich_aendern("leeren")).fehler || ""; await zeigeUeber();
};
async function oeffneWissen() { $("wissen-meldung").textContent = ""; await zeigeWissen(); $("d-wissen").showModal(); }
async function wissenAktion(was, fertig, ...args) {
  const r = await pywebview.api[was](...args);
  $("wissen-meldung").className = r.fehler ? "fehler" : ""; $("wissen-meldung").textContent = r.fehler || r.ok || ("wert" in r ? fertig(r.wert) : ""); await zeigeWissen();
}
$("wissen-dazu").onclick = () => wissenAktion("wissen_zusammen", n => `Zusammengeführt, ${n} neue Verbindungen.`);
$("wissen-zurueck").onclick = () => wissenAktion("wissen_zurueck", () => "Der Stand vor dem Zusammenführen ist wieder da.");
$("wissen-kopie").onclick = () => wissenAktion("wissen_speichern", () => "");
$("wissen-sammeln").onchange = e => wissenAktion("wissen_sammeln", () => "", e.target.checked);
$("b-ordner").onclick = async () => {
  if (laeuft) return;
  const r = await pywebview.api.ordner_waehlen(); if (r.name) ordner = r;
  if (r.name || r.fehler) zeigeAnhaenge(r.fehler || r.hinweis);
};
function aenderungsfeld(a) {
  const f = el("div", "aenderung"), pre = el("pre"), b = el("button", "", "Übernehmen"), x = el("p", "fehler"), kopf = el("strong", "", `${a.neu ? "Neue Datei" : "Änderung an"} ${a.pfad}`);
  for (const z of a.zeilen) pre.append(el("span", z[0] === "+" ? "plus" : z[0] === "-" ? "minus" : z.startsWith("@@") ? "stelle" : "", z.startsWith("@@") ? "…" : z));
  let an = false; b.type = "button"; pre.tabIndex = 0;
  b.onclick = async () => {
    const r = await pywebview.api.aenderung(a.id, !an); x.textContent = r.fehler || "";
    if (!r.fehler) { an = !an; b.textContent = an ? "Rückgängig machen" : "Übernehmen"; kopf.textContent = `${an ? "Übernommen:" : a.neu ? "Neue Datei" : "Änderung an"} ${a.pfad}`; }
  };
  f.append(kopf, pre, b, x); return f;
}
function marke(a) { const s = el("span", "anhang", a.name); s.append(el("small", "", a.info)); return s; }
async function haengeAn(dateien) {
  let fehler = "";
  for (const d of dateien) {
    try {
      if (d.size > 40e6 || (!d.type.startsWith("image/") && d.size > 15e6)) { fehler = `${d.name}: Die Datei ist zu groß.`; continue; }
      const r = await pywebview.api.anhaengen(d.name, await b64(d.type.startsWith("image/") && d.type !== "image/svg+xml" ? await alsBild(d) : d));
      if (r.fehler) fehler = `${d.name}: ${r.fehler}`; else anhaenge.push(r);
    } catch { fehler = `${d.name}: Die Datei konnte nicht gelesen werden.`; }
  }
  zeigeAnhaenge(fehler); $("frage").focus();
}
$("b-datei").onclick = () => $("datei").click();
$("datei").onchange = async () => { const d = [...$("datei").files]; $("datei").value = ""; await haengeAn(d); };
$("frage").onpaste = e => { const d = [...e.clipboardData.files]; if (d.length) { e.preventDefault(); haengeAn(d); } };
let ziehen = 0;
const mitDatei = e => e.dataTransfer?.types.includes("Files");
addEventListener("dragenter", e => { if (mitDatei(e)) { ziehen++; document.body.classList.add("ziehen"); } });
addEventListener("dragleave", e => { if (mitDatei(e) && --ziehen <= 0) { ziehen = 0; document.body.classList.remove("ziehen"); } });
addEventListener("dragover", e => { if (mitDatei(e)) e.preventDefault(); });
addEventListener("drop", e => { if (!mitDatei(e)) return; e.preventDefault(); ziehen = 0; document.body.classList.remove("ziehen"); haengeAn([...e.dataTransfer.files]); });

function neueRunde(frage) {
  $("leer")?.remove();
  document.querySelectorAll(".nachfragen, .original, .zusammen").forEach(b => b.remove());  // geht nur in der letzten Runde
  const box = el("section", "runde"), plan = el("p", "plan", "Wer kann etwas beitragen?"), gitter = el("div", "spalten");
  box.append(el("h3", "", frage), ...anhaenge.map(marke), plan, gitter);
  runde = { box, plan, karten: {} };
  for (const k of KIS) {
    const karte = el("article", "beitrag still"), an = status.aktiv.includes(k);
    const c = { karte, rolle: el("div", "rolle", an ? "Überlegt" : "Nicht verbunden"), meldung: el("div", "meldung"),
      inhalt: el("div", "inhalt"), fehler: el("p", "fehler"), fuss: el("div", "fuss"), original: el("div", "original"), basis: "beitrag", text: "" };
    karte.setAttribute("aria-label", status.kis[k].name);
    karte.append(c.rolle, c.meldung, c.inhalt, c.fehler, c.fuss, c.original);
    gitter.append(karte); runde.karten[k] = c;
  }
  $("verlauf").append(box); box.scrollIntoView({ block: "start" });
}
// Wohin ein Beitrag gehört: in die Karte der KI, darunter (gegenseitiges Lesen) oder in das gemeinsame Ergebnis.
function ziel(e) {
  const c = runde.karten[e.ki];
  if (e.rolle !== "pruefung" && e.rolle !== "gemeinsam") return c;
  const wo = e.rolle === "gemeinsam" ? runde : c;
  if (!wo[e.rolle]) {
    const karte = el(e.rolle === "gemeinsam" ? "article" : "div"), z = { karte, basis: e.rolle === "gemeinsam" ? "beitrag gemeinsam" : "pruefung",
      rolle: el("div", "rolle"), inhalt: el("div", "inhalt"), fehler: el("p", "fehler"), fuss: el("div", "fuss"), text: "" };
    karte.append(z.rolle, z.inhalt, z.fehler, z.fuss);
    if (e.rolle === "gemeinsam") runde.box.append(karte); else c.original.before(karte);
    wo[e.rolle] = z;
  }
  return wo[e.rolle];
}
function kopiere(text) {
  const t = el("textarea"); t.value = text; document.body.append(t); t.select();
  const ok = document.execCommand("copy"); t.remove(); return ok;
}
function originalKnopf(k) {
  const c = runde.karten[k], b = el("button", "", "Im Original öffnen"), name = status.kis[k].name;
  b.type = "button"; b.title = `Kopiert die Frage samt Beiträgen der anderen und öffnet ${name} im Browser, mit allen Funktionen dort`;
  b.onclick = async () => {
    const ok = kopiere(await pywebview.api.original(k));
    await pywebview.api.original_oeffnen(k);
    const p = el("p", "meldung", ok ? `Die Frage ist kopiert. Füge sie bei ${name} mit Strg+V ein und hol die Antwort hierher zurück. Anhänge musst du dort selbst hinzufügen.`
      : "Kopieren hat nicht geklappt. Bitte kopiere die Frage selbst."), t = el("textarea"), n = el("button", "", "Antwort übernehmen"), f = el("p", "fehler");
    t.rows = 2; t.placeholder = `Antwort von ${name} hier einfügen`; t.setAttribute("aria-label", t.placeholder); n.type = "button";
    n.onclick = async () => {
      const r = await pywebview.api.einfuegen(k, t.value);
      if (r.fehler) { f.textContent = r.fehler; return; }
      c.text = t.value; c.karte.className = c.basis; c.rolle.textContent = "Antwort aus dem Original"; c.fehler.textContent = "";
      c.pruefung?.karte.remove(); delete c.pruefung;
      markdown(c.inhalt, c.text); c.fuss.replaceChildren(bewertung(r.id)); c.original.replaceChildren(originalKnopf(k));
      zusammenKnopf(r.anzahl);
    };
    c.original.replaceChildren(p, t, n, f);
  };
  return b;
}
function zusammenKnopf(anzahl) {
  runde.box.querySelector(".zusammen")?.remove();
  if (anzahl < 2 || !status.aktiv.length) return;
  const b = el("button", "zusammen", "Voneinander lernen lassen"); b.type = "button";
  b.title = "Die KIs lesen die Beiträge der anderen, berichtigen Fehler und schreiben ein gemeinsames Ergebnis";
  b.onclick = async () => { b.remove(); setzeLauf(true); const r = await pywebview.api.zusammen(); if (r.fehler) { setzeLauf(false); runde.plan.textContent = r.fehler; } };
  runde.box.append(b);
}
function dateifeld(d) {
  const p = el("p", "datei"), b = el("button", "", "Speichern"); b.type = "button";
  b.onclick = async () => { const r = await pywebview.api.datei_speichern(d.id, d.name); if (r.ok || r.fehler) b.textContent = r.ok || r.fehler; };
  p.append(d.name + " ", b); return p;
}
function nachfrageKnopf(k, text = "Trotzdem fragen") {
  const b = el("button", "nachfragen", text); b.disabled = laeuft;
  b.onclick = async () => { setzeLauf(true); const r = await pywebview.api.einzeln(k); if (r.fehler) { setzeLauf(false); runde.karten[k].fehler.textContent = r.fehler; } };
  return b;
}
function bildfeld(name) {
  const f = el("figure", "bild"), i = el("img"), b = el("button", "", "Bild speichern"); b.type = "button";
  i.alt = "Von der KI erzeugtes Bild";
  pywebview.api.bild(name).then(d => i.src = d, () => f.replaceChildren(el("p", "fehler", "Das Bild wurde nicht gefunden.")));
  b.onclick = async () => { const r = await pywebview.api.bild_speichern(name); if (r.ok || r.fehler) b.textContent = r.ok || r.fehler; };
  f.append(i, b); return f;
}
function bewertung(id) {
  const box = document.createDocumentFragment(), paar = [["Hilfreich", 1], ["Nicht hilfreich", 0]].map(([t, w]) => {
    const b = el("button", "", t); b.setAttribute("aria-pressed", "false");
    b.onclick = async () => {
      const an = b.getAttribute("aria-pressed") !== "true";
      await pywebview.api.bewerten(id, an ? w : null);
      paar.forEach(x => x.setAttribute("aria-pressed", String(an && x === b)));
    };
    return b;
  });
  box.append(...paar); return box;
}

const REAKTION = {
  meldungskosten: e => buche(e.kosten),
  plan: e => {
    runde.plan.textContent = `${[e.kategorie, ...e.themen].join(", ")}. ${e.grund}`;
    for (const [k, b] of Object.entries(e.meldungen)) {
      const c = runde.karten[k], rat = e.modus === "empfehlung", dran = !rat && (k === e.lead || e.weitere.includes(k));
      c.meldung.textContent = e.hub ? `${dran && k === e.lead ? `Ziel: ${b.beitrag} ` : ""}(allein bis zum Ziel etwa ${zahl(100 * b.kosten * b.fragen, 2)} Cent)`
        : `${b.beitrag} (Aussicht ${Math.round(b.qualitaet)} %${rat ? `, etwa ${euro(b.kosten)}` : ""})`;
      c.rolle.textContent = dran ? "Wartet" : e.hub ? "Nicht nötig" : b.beitragen ? "Hält sich zurück" : "Hat nichts beizutragen";
      c.meldung.title = `Selbst geschätzt: ${b.eignung} %\nMit Erfahrung aus Bewertungen: ${Math.round(b.qualitaet)} %\nAussicht, mit einer Frage ans Ziel zu kommen: ${Math.round(b.chance)} %\nBis zum Ziel: etwa ${fragen(Math.round(10 * b.fragen) / 10)}, ${zahl(100 * b.zielkosten, 2)} Cent`;
      if (rat && k === e.lead) { c.rolle.textContent = "Empfohlen"; c.karte.className = "beitrag lead"; }
      if (!dran) c.fuss.replaceChildren(nachfrageKnopf(k, rat ? "Jetzt fragen" : undefined));
    }
  },
  start: e => {
    const c = ziel(e), name = status.kis[e.ki].name; c.text = ""; c.inhalt.replaceChildren(); c.fuss.replaceChildren(); c.fehler.textContent = ""; c.gelesen?.remove(); delete c.gelesen; c.inhalt.parentElement.querySelectorAll(".gemerkt").forEach(x => x.remove());
    c.titel = { haupt: "Antwort", ergaenzung: "Ergänzung", pruefung: "Nach dem Lesen der anderen", gemeinsam: `Gemeinsames Ergebnis, geschrieben von ${name}` }[e.rolle];
    c.karte.className = c.basis + (["haupt", "gemeinsam"].includes(e.rolle) ? " lead" : "");
    c.rolle.textContent = e.bild ? "Bild entsteht" : e.web ? c.titel + " kommt, mit Internetsuche" : e.rolle === "pruefung" ? "Liest die anderen Beiträge" : c.titel + " kommt";
  },
  liest: e => {
    const c = ziel(e); c.text = ""; c.inhalt.replaceChildren();
    if (!c.gelesen) { c.gelesen = el("div", "meldung"); c.inhalt.before(c.gelesen); }
    if (e.dateien.length) c.gelesen.append(el("div", "", `Gelesen: ${e.dateien.join(", ")}`));
    for (const n of e.nicht) c.gelesen.append(el("div", "", `Nicht gelesen: ${n}`));
  },
  ende: e => {
    const c = ziel(e); buche(e.kosten);
    if (e.fehler) { c.rolle.textContent = "Ausgefallen"; c.fehler.textContent = e.fehler; c.karte.className = c.basis + " still"; return; }
    if (e.nichts) { c.rolle.textContent = e.rolle === "pruefung" ? "Hat gelesen, nichts zu berichtigen" : "Hat nichts zu ergänzen"; c.inhalt.replaceChildren(); c.karte.className = c.basis + " still"; }
    else { c.rolle.textContent = c.titel + (e.abgebrochen ? " (abgebrochen)" : ""); c.text = e.text ?? c.text; markdown(c.inhalt, c.text);
      for (const n of e.bilder || []) c.inhalt.append(bildfeld(n)); for (const d of e.dateien || []) c.inhalt.append(dateifeld(d));
      for (const a of e.aenderungen || []) c.inhalt.append(aenderungsfeld(a)); }
    if (!["pruefung", "gemeinsam"].includes(e.rolle) && !e.nichts) c.beitrag = true;
    if (e.gemerkt) { c.inhalt.after(el("div", "meldung gemerkt", `Fürs Kollektiv gemerkt: ${e.gemerkt} ${e.gemerkt === 1 ? "Zusammenhang" : "Zusammenhänge"}`)); if (ordner) { ordner.wissen += e.gemerkt; $("b-wissen").textContent = `Wissen (${ordner.wissen})`; } }
    const ich = t => t.replace(/^Mensch /, `${status.profil.name || "Du"}: `);
    for (const [liste, was] of [[e.ich_neu, "Über dich gemerkt"], [e.ich_vorbei, "Gilt nicht mehr"]]) if (liste?.length) c.inhalt.after(el("div", "meldung gemerkt", `${was}: ${liste.map(ich).join(", ")}`));
    c.fuss.replaceChildren(messwerte(e));
    if (e.id) c.fuss.append(bewertung(e.id));
  },
  ziel: e => zeigeZiel(e.stand),
  fertig: e => {
    if (e.grund) runde.plan.textContent = e.grund;
    for (const c of Object.values(runde.karten)) if (["Wartet", "Überlegt"].includes(c.rolle.textContent)) c.rolle.textContent = "Nicht gefragt";
    for (const k of KIS) runde.karten[k].original.replaceChildren(originalKnopf(k));
    const bild = runde.box.querySelector(".bild");
    if (!runde.gemeinsam && !bild) zusammenKnopf(Object.values(runde.karten).filter(c => c.beitrag).length);
    setzeLauf(false);
  },
};
async function takt() {
  try {
    if (laeuft) {
      const neu = new Set();  // Ziele, deren Text sich geändert hat
      for (const e of await pywebview.api.ereignisse()) {
        if (e.typ === "text") { const c = ziel(e); c.text += e.text; neu.add(c); }
        else { REAKTION[e.typ](e); if (e.typ === "ende") neu.delete(ziel(e)); }
      }
      for (const c of neu) markdown(c.inhalt, c.text);
    }
  } finally { setTimeout(takt, 100); }
}

$("eingabe").onsubmit = async ev => {
  ev.preventDefault();
  const frage = $("frage").value.trim();
  if (!frage || laeuft) return;
  // Gesperrt, solange noch offen ist, ob die Frage hinausgeht. Bis dahin verlässt nichts den Rechner.
  setzeLauf(true);
  const sende = ok => pywebview.api.fragen(frage, document.querySelector("[name=modus]:checked").value, $("tiefe").value, $("frueher").checked, ok);
  let r = await sende(false);
  if (r.warnung) { if (!await darfSenden(r.warnung)) { setzeLauf(false); $("frage").focus(); return; } r = await sende(true); }
  neueRunde(frage);
  if (r.fehler) { runde.plan.textContent = r.fehler; setzeLauf(false); } else { $("frage").value = ""; anhaenge = []; zeigeAnhaenge(); }
};
$("frage").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("eingabe").requestSubmit(); } };
$("stopp").onclick = () => { $("stopp").disabled = true; pywebview.api.stoppen(); };
const fragen = n => `${zahl(n, n % 1 ? 1 : 0)} ${n === 1 ? "Frage" : "Fragen"}`;
function zeigeZiel(z) {
  if (!z) { $("zielstand").replaceChildren(); return; }
  const text = el("span", "", `Dieses Ziel: ${fragen(z.runden)}, ${zahl(100 * z.kosten, 2)} Cent bisher${z.erwartet == null ? "" : ` (erwartet ${zahl(100 * z.erwartet, 2)} Cent)`}`);
  text.title = `Begonnen mit: ${z.frage}`;
  const knopf = (name, stand) => { const b = el("button", "", name); b.type = "button";
    b.onclick = async () => { if (laeuft) return; const r = await pywebview.api.ziel_beenden(stand); if (!r.fehler) { zeigeZiel(r.stand); $("frage").focus(); } }; return b; };
  $("zielstand").replaceChildren(text, knopf("Ziel erreicht", "erreicht"), knopf("Aufgegeben", "aufgegeben"));
  if (z.teuer) $("zielstand").append(el("span", "teuer", "Das kostet schon mehr als doppelt so viel wie erwartet. Oft hilft es, genau zu sagen, was noch fehlt, oder die Arbeitsweise zu wechseln."));
}
function leeren() { zeigeZiel(null);  $("verlauf").replaceChildren(Object.assign(el("p", "", "Neues Gespräch. Was möchtest du wissen?"), { id: "leer" })); }
$("b-neu").onclick = async () => { if (!laeuft && !(await pywebview.api.neu()).fehler) { leeren(); anhaenge = []; zeigeAnhaenge(); } };
function darfSenden(funde) {
  $("funde").replaceChildren(...funde.map(f => el("li", "", f)));
  $("warn-wer").textContent = status.demo ? "In der Demo wird nichts verschickt." : `Beim Senden geht es an: ${status.aktiv.map(k => status.kis[k].name).join(", ")}.`;
  const d = $("d-warnung"); d.returnValue = ""; d.showModal();
  return new Promise(ok => d.addEventListener("close", () => ok(d.returnValue === "ja"), { once: true }));
}
function zeigeProfil() {
  const p = status.profil; $("ich-titel").textContent = p.name ? "Dein Profil" : "Willkommen, leg dein Profil an";
  $("ich-name").value = p.name; $("ich-warnen").checked = p.warnen; $("ich-teilen").checked = p.teilen;
  $("ich-ordner").textContent = p.ordner; $("ich-fehler").textContent = ""; $("d-ich").showModal(); $("ich-name").focus();
}
$("b-ich").onclick = zeigeProfil;
$("ich-oeffnen").onclick = () => pywebview.api.ordner_oeffnen();
$("ich-speichern").onclick = async () => {
  const name = $("ich-name").value.trim();
  if (!name) { $("ich-fehler").textContent = "Bitte gib einen Namen ein. Ein Spitzname reicht."; return; }
  const r = await pywebview.api.profil_speichern(name, $("ich-warnen").checked, $("ich-teilen").checked);
  if (r.fehler) { $("ich-fehler").textContent = r.fehler; return; }
  $("d-ich").close(); await lade();
};
$("ich-name").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("ich-speichern").click(); } };
// Nur sichtbar, wenn die optionale Erweiterung kollektiv/abo.py vorhanden ist.
function aboZeile(k) {
  const z = el("div", "abo"), s = el("p", "", "Anmeldung wird geprüft"), b = el("button", "", "Mit Konto anmelden"), l = el("label", "", "Über mein Konto nutzen"), c = el("input");
  c.type = "checkbox"; c.id = "abo-" + k; c.checked = status.abo.includes(k); l.prepend(c); s.id = "abostatus-" + k; s.setAttribute("role", "status");
  b.type = "button"; b.id = "login-" + k; b.disabled = true;
  b.onclick = async () => {
    const neu = b.dataset.da === "1", r = await pywebview.api.anmelden(k);
    s.textContent = r.fehler || "Melde dich jetzt im Browser an, zum Beispiel mit „Weiter mit Google“." + (neu ? "" : " Diese Anzeige ändert sich dann von selbst.");
    if (!r.fehler && !neu) warteAufAnmeldung(k);
  };
  z.append(s, b, l); return z;
}
async function warteAufAnmeldung(k) {
  for (let i = 0; i < 45; i++) {  // höchstens etwa drei Minuten und nur, solange das Fenster offen ist
    await new Promise(r => setTimeout(r, 4000));
    if (!$("d-einst").open || !$("abostatus-" + k)) return;
    if ((await pywebview.api.abo_status())[k] !== "bereit") continue;
    if (!$("abo-" + k)) return;
    $("abo-" + k).checked = true; await zeigeAboStatus(); $("abostatus-" + k).textContent = "Angemeldet. Klick jetzt auf „Speichern“."; return;
  }
  if ($("abostatus-" + k)) $("abostatus-" + k).textContent = "Noch nicht angemeldet. Versuch es noch einmal.";
}
async function zeigeAboStatus() {
  const st = await pywebview.api.abo_status();
  for (const [k, w] of Object.entries(st)) if ($("abostatus-" + k)) {
    const b = $("login-" + k), an = $("abo-" + k).checked;
    $("abostatus-" + k).textContent = w === "bereit" ? (an ? "✓ Mit deinem Konto angemeldet" : "Angemeldet, wird aber noch nicht genutzt") : w === "fehlt" ? `Dafür muss ${status.werkzeug[k]} installiert sein.` : "Nicht angemeldet";
    b.disabled = w === "fehlt"; b.dataset.da = w === "bereit" ? "1" : ""; b.textContent = w === "bereit" ? "Anderes Konto" : "Mit Konto anmelden";
    if (w === "fehlt" && !an) $("abo-" + k).disabled = true;
  }
}
$("b-einst").onclick = () => {
  $("einst-fehler").textContent = "";
  $("felder").replaceChildren(...KIS.map(k => {
    const da = status.schluessel.includes(k), konto = !!status.werkzeug[k], f = el("section", "zugang"), z = el("div", "feld"), l = el("label", "", "API-Schlüssel"), i = el("input");
    i.type = "password"; i.id = "key-" + k; l.htmlFor = i.id; i.autocomplete = "off"; i.placeholder = da ? "gespeichert" : "Schlüssel einfügen";
    const x = el("button", "", "Entfernen"); x.type = "button"; x.hidden = !da;
    x.onclick = () => { i.dataset.weg = "1"; i.value = ""; i.placeholder = "wird beim Speichern entfernt"; };
    const h = el("button", "", "Anmelden und Schlüssel holen"); h.type = "button"; h.id = "holen-" + k;
    h.onclick = async () => { await pywebview.api.schluessel_holen(k); hilfe.textContent = "Melde dich im Browser an, erstelle dort einen Schlüssel, kopier ihn und füg ihn hier ein."; i.focus(); };
    const hilfe = el("p", "meldung", da ? "✓ Schlüssel gespeichert" : konto ? "" : "Dieser Anbieter gibt anderen Programmen nur über einen Schlüssel Zugang. Das machst du einmal.");
    z.append(l, i, x);
    f.append(el("h3", "", status.kis[k].name));
    if (konto) { const d = el("details"); d.append(el("summary", "", "Stattdessen einen API-Schlüssel nutzen"), h, hilfe, z); d.open = da && !status.abo.includes(k); f.append(aboZeile(k), d); }
    else f.append(h, hilfe, z);
    return f;
  }));
  $("d-einst").showModal(); zeigeAboStatus();
};
$("speichern").onclick = async () => {
  try {
    const r = await pywebview.api.schluessel(Object.fromEntries(KIS.map(k => { const i = $("key-" + k); return [k, i.value || (i.dataset.weg ? null : "")]; })),
      KIS.filter(k => $("abo-" + k)?.checked));
    if (r.fehler) { $("einst-fehler").textContent = r.fehler; return; }
    $("felder").replaceChildren(); $("d-einst").close(); leeren(); await lade();
  } catch { $("einst-fehler").textContent = "Speichern hat nicht geklappt."; }
};
const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attr, text) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attr)) e.setAttribute(k, v); if (text != null) e.textContent = text; return e; };
const kurz = (t, n) => t.length > n ? t.slice(0, n - 1) + "…" : t;

function zeichneGraph(g) {
  const themen = g.themen.slice(0, 16), H = Math.max(3 * 64, g.bereiche.length * 40, themen.length * 30) + 30;
  const bild = svg("svg", { id: "graph", viewBox: `0 0 800 ${H}`, role: "group", "aria-label": "Kompetenzgraph" });
  const y = (i, n) => 30 + (H - 30) * (i + .5) / n;
  const orte = {}, kanten = [], knoten = [];
  const lege = (art, liste, x, b, n) => liste.forEach((e, i) => { orte[art + e.id] = { x, b, y: y(i, liste.length), art, id: e.id, text: kurz(e.text, n), voll: e.text }; });
  lege("ki", KIS.map(k => ({ id: k, text: status.kis[k].name })), 0, 110, 14);
  lege("bereich", g.bereiche.map(b => ({ id: b, text: b })), 290, 150, 20);
  lege("thema", themen.map(t => ({ id: t.name, text: t.name })), 590, 210, 28);
  [["KI", 0], ["Bereich", 290], ["Thema", 590]].forEach(([t, x]) => bild.append(svg("text", { x, y: 14, class: "titel" }, t)));
  const linie = (a, b, attr, titel) => {
    const x1 = a.x + a.b, m = (x1 + b.x) / 2, p = svg("path", { d: `M${x1},${a.y} C${m},${a.y} ${m},${b.y} ${b.x},${b.y}`, ...attr });
    if (titel) p.append(svg("title", {}, titel));
    kanten.push({ p, enden: [a, b] }); bild.append(p);
  };
  for (const w of g.werte) if (w.art === "bereich") {
    const q = w.bewertet ? Math.round(100 * w.hilfreich / w.bewertet) : 0;
    linie(orte["ki" + w.ki], orte["bereich" + w.name], w.bewertet
      ? { stroke: `color-mix(in oklab, var(--wasser) ${20 + .8 * q}%, var(--linie))`, "stroke-width": 1.5 + Math.min(8, 1.5 * Math.sqrt(w.bewertet)) }
      : { stroke: "var(--leise)", "stroke-width": 1.5, "stroke-dasharray": "4 4" },
      `${status.kis[w.ki].name}, ${w.name}: ${w.hilfreich} von ${w.bewertet} hilfreich`);
  }
  for (const t of themen) linie(orte["bereich" + t.bereich], orte["thema" + t.name], { stroke: "var(--linie)", "stroke-width": 1.5 });
  const waehle = o => {
    const nachbarn = new Set([o]);
    if (o) for (const k of kanten) if (k.enden.includes(o)) k.enden.forEach(e => nachbarn.add(e));
    // Beim Thema gehört auch der Weg über den Bereich zu den KIs dazu.
    const naehe = k => !o || k.enden.includes(o) || (o.art === "thema" && nachbarn.has(k.enden[1]) && g.werte.some(w => w.art === "thema" && w.name === o.id && w.ki === k.enden[0].id));
    kanten.forEach(k => k.p.classList.toggle("blass", !naehe(k)));
    knoten.forEach(k => k.e.setAttribute("aria-pressed", String(k.o === o)));
    $("details").replaceChildren(...details(g, o));
  };
  let aktiv = null;
  for (const o of Object.values(orte)) {
    const e = svg("g", { tabindex: 0, role: "button", "aria-pressed": "false", "aria-label": o.voll });
    e.append(svg("rect", { x: o.x + .5, y: o.y - 13, width: o.b - 1, height: 26, rx: 6 }), svg("text", { x: o.x + 10, y: o.y + 4.5 }, o.text), svg("title", {}, o.voll));
    e.onclick = () => waehle(aktiv = aktiv === o ? null : o);
    e.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); e.onclick(); } };
    knoten.push({ e, o }); bild.append(e);
  }
  return [bild, () => waehle(null)];
}
function details(g, o) {
  const zeile = (name, w) => [name, w.bewertet ? `${w.hilfreich} von ${w.bewertet}` : "–", `${w.selbst} %`, euro(w.kosten), w.tokens == null ? null : zahl(w.tokens), w.sekunden == null ? null : `${zahl(w.sekunden, 1)} s`];
  const kopf = x => [x, "Hilfreich", "Selbst geschätzt", "Kosten", "Tokens", "Zeit"];
  const name = w => status.kis[w.ki].name;
  if (!o) return [el("h3", "", "Alle Bereiche"), tabelle(kopf("KI und Bereich"), g.werte.filter(w => w.art === "bereich").map(w => zeile(`${name(w)}, ${w.name}`, w)))];
  const w = o.art === "ki" ? g.werte.filter(x => x.ki === o.id) : g.werte.filter(x => x.art === o.art && x.name === o.id);
  return [el("h3", "", o.voll), w.length ? tabelle(kopf(o.art === "ki" ? "Bereich oder Thema" : "KI"), w.map(x => zeile(o.art === "ki" ? x.name : name(x), x))) : el("p", "", "Noch keine Beiträge.")];
}
$("b-profil").onclick = async () => {
  const g = await pywebview.api.graph();
  if (!g.bereiche.length) $("profil").replaceChildren(el("p", "", "Noch leer. Stell Fragen und bewerte die Antworten, dann wächst hier der Graph."));
  else { const [bild, start] = zeichneGraph(g), d = el("div"); d.id = "details"; $("profil").replaceChildren(bild, d); start(); }
  $("d-profil").showModal();
};
async function zeigeGemeinschaft() {
  const g = await pywebview.api.gemeinschaft(), name = k => status.kis[k].name, teile = [];
  teile.push(el("h3", "", "Was andere gelernt haben"), g.werte.length
    ? tabelle(["KI und Bereich", "Hilfreich", "Bewertungen", "Personen"], g.werte.map(w => [`${name(w.ki)}, ${w.bereich}`, `${Math.round(w.quote)} %`, zahl(w.bewertungen), zahl(w.personen)]))
    : el("p", "", "Noch leer. Sobald andere ihre Datei teilen, steht das Ergebnis hier."));
  if (g.personen.length) {
    const t = tabelle(["Person", "Bewertungen", "Stand", "Hinweis", ""], g.personen.map(p => [p.person.slice(0, 8), zahl(p.bewertungen), p.stand,
      p.fuer_alle ? "für alle ausgeschlossen" : p.gesperrt ? "ausgeschlossen" : p.auffaellig ? "weicht stark ab" : "", ""]));
    g.personen.forEach((p, i) => {
      const z = t.rows[i + 1]; if (p.gesperrt) z.className = "weg";
      if (p.fuer_alle) return;
      const b = el("button", "", p.gesperrt ? "Wieder aufnehmen" : "Ausschließen"); b.type = "button";
      b.setAttribute("aria-label", `${b.textContent}: ${p.person.slice(0, 8)}`);
      b.onclick = async () => { await pywebview.api.ausschliessen(p.person, !p.gesperrt); zeigeGemeinschaft(); };
      z.lastElementChild.append(b);
    });
    teile.push(el("h3", "", "Personen"), t, el("p", "meldung", "Ausschließen entfernt alle Bewertungen dieser Person aus deiner Auswahl. „Weicht stark ab“ ist ein Hinweis, kein Beweis."));
  }
  if (g.fehlerhaft) teile.push(el("p", "fehler", `${g.fehlerhaft} ungültige Dateien wurden übersprungen.`));
  teile.push(el("h3", "", "Deine Datei"));
  if (!status.profil.teilen) teile.push(el("p", "", "Teilen ist ausgeschaltet. Wenn du deine Bewertungen teilen möchtest, schalte es in deinem Profil ein."));
  else if (g.paket?.werte.length) {
    const b = el("button", "", "Datei speichern"); b.type = "button"; b.onclick = () => gemAktion("teilen");
    teile.push(el("p", "", `Genau das steht darin, dazu deine zufällige Kennung ${g.paket.person.slice(0, 8)}… und der Monat ${g.paket.stand}. Fragen, Antworten und Themen bleiben privat.`),
      tabelle(["Modell und Bereich", "Hilfreich", "Kosten je Antwort"], g.paket.werte.map(w => [`${w.modell}, ${w.bereich}`, `${w.hilfreich} von ${w.bewertet}`, dollar(w.kosten)])), b);
  } else teile.push(el("p", "", g.paket ? "Bewerte zuerst ein paar Antworten." : "In der Demo gibt es nichts zu teilen."));
  $("gem").replaceChildren(...teile);
}
async function gemAktion(was) {
  const r = await pywebview.api[was](); await zeigeGemeinschaft();
  $("gem-meldung").className = r.fehler ? "fehler" : ""; $("gem-meldung").textContent = r.fehler || r.ok || "";
}
$("gem-dazu").onclick = () => gemAktion("hinzufuegen");
$("b-gem").onclick = async () => { $("gem-meldung").textContent = ""; await zeigeGemeinschaft(); $("d-gem").showModal(); };
function tabelle(kopf, zeilen) {
  const t = el("table"); t.insertRow().append(...kopf.map(x => el("th", "", x)));
  for (const [name, ...zellen] of zeilen) { const z = t.insertRow(); z.append(el("th", "", name)); for (const x of zellen) z.insertCell().textContent = x ?? "–"; }
  return t;
}
async function zeigeVerbrauch() {
  const v = await pywebview.api.verbrauch(), namen = KIS.map(k => status.kis[k].name), w = f => KIS.map(k => v.ki[k] ? f(v.ki[k]) : null);
  const preis = k => `${zahl(v.preise[k].eingabe, 2)} / ${zahl(v.preise[k].ausgabe, 2)} $`;
  const cent = x => `${zahl(100 * x, 2)} Cent`, punkt = k => v.abos[k] && v.abos[k].woche / 100;
  const teile = [tabelle(["Durchschnitt pro Antwort", ...namen], [
    ["1 Prozentpunkt der Woche kostet", ...KIS.map(k => punkt(k) ? cent(punkt(k)) : null)],
    ["Verbrauchte Prozentpunkte", ...KIS.map(k => punkt(k) && v.ki[k] ? zahl(v.ki[k].kosten / punkt(k), 3) : null)],
    ["Kosten", ...w(x => cent(x.kosten))],
    ["Grundlage", ...KIS.map(k => !v.ki[k] ? null : v.gemessen.includes(k) ? "gemessen" : punkt(k) ? "Schätzung" : "Listenpreis")],
    ["Antworten bisher", ...w(x => zahl(x.n))],
    ["Tokens gelesen", ...w(x => zahl(x.eingabe))],
    ["Tokens geschrieben, samt Nachdenken", ...w(x => zahl(x.ausgabe))],
    ["Anteil fürs Schreiben", ...w(x => `${x.schreibanteil} %`)],
    ["Antwortzeit", ...w(x => `${zahl(x.sekunden, 1)} s`)],
    ["Kosten je hilfreicher Antwort", ...w(x => x.je_hilfreich == null ? null : cent(x.je_hilfreich))],
    ["Listenpreis je 1 Mio. Tokens, Lesen / Schreiben", ...KIS.map(preis)]])];
  const bereiche = [...new Set(v.bereich.map(x => x.kategorie))].sort();
  if (bereiche.length) teile.push(el("h3", "", "Nach Aufgabe: geschriebene Tokens und Kosten"), tabelle(["Bereich", ...namen],
    bereiche.map(b => [b, ...KIS.map(k => { const x = v.bereich.find(y => y.ki === k && y.kategorie === b); return x ? `${zahl(x.ausgabe)}, ${cent(x.kosten)}` : null; })])));
  const geld = x => zahl(x, 2) + " €", abo = k => v.abos[k];
  const real = [el("h3", "", "Bisherige Realkosten"), tabelle(["KI", "Abrechnung", "Diese Woche verbraucht", "Kosten durch die App"],
    [...v.summen.map(x => [status.kis[x.ki]?.name || x.ki, abo(x.ki) ? `Abo, ${geld(abo(x.ki).woche)} je Woche` : `nach Verbrauch${v.guthaben[x.ki] == null ? "" : `, noch ${zahl(v.guthaben[x.ki], 2)} $ Guthaben`}`,
      abo(x.ki)?.prozent == null ? null : `${zahl(abo(x.ki).prozent)} %, also ${geld(abo(x.ki).prozent * abo(x.ki).bonus / 100 * abo(x.ki).woche)}${abo(x.ki).bonus > 1 ? " ohne Bonus" : ""}`, geld(x.real)]),
     ["Insgesamt", null, null, geld(v.gesamt)]])];
  if (v.gesamt > 0) real.push(el("p", "", `Davon entfallen ${geld(v.abstimmung)} (${zahl(100 * v.abstimmung / v.gesamt, 1)} %) auf Meldungen und Rückmeldungen ohne Ergänzung.`));
  for (const k of KIS.filter(abo)) {
    const zeile = el("label", "", `${status.kis[k].name}-Abo, Euro im Monat `), feld = el("input"), hinweis = el("span", "fehler");
    feld.inputMode = "decimal"; feld.value = String(abo(k).monat).replace(".", ","); feld.size = 6;
    feld.onchange = async () => { const r = await pywebview.api.abopreis(k, feld.value); if (r.fehler) hinweis.textContent = r.fehler; else zeigeVerbrauch(); };
    const doppelt = el("label", "", " derzeit doppeltes Guthaben"), haken = el("input"), reihe = el("div", "abopreis");
    haken.type = "checkbox"; haken.checked = abo(k).bonus > 1; doppelt.prepend(haken);
    haken.onchange = async () => { await pywebview.api.abobonus(k, haken.checked); zeigeVerbrauch(); };
    zeile.append(feld); reihe.append(zeile, doppelt, hinweis); real.push(reihe);
  }
  if (KIS.some(abo)) real.push(el("p", "meldung", "Beim Abo gilt: Preis eines Prozentpunkts mal verbrauchte Prozentpunkte. Dafür liest die App den Stand vor und nach jeder Frage. Bis genug Messungen da sind, steht unten „Schätzung“. Geschenktes Guthaben ist herausgerechnet, also so, als hättest du nur das bezahlte. Nimm den Haken weg, sobald der Bonus endet. Nutzt du das Abo auch anderswo, steckt das in der dritten Spalte mit drin."));
  const WEISE = { auto: "Automatisch", sparsam: "Sparsam", team: "Team", gemeinsam: "Gemeinsam", alle: "Alle", gemischt: "Gemischt" }, STAND = { offen: "offen", erreicht: "erreicht", aufgegeben: "aufgegeben" };
  const ziele = [el("h3", "", "Kosten bis zum Ziel")];
  if (!v.ziele.length) ziele.push(el("p", "", "Noch keine Ziele. Ein Ziel beginnt mit deiner nächsten Frage und endet, wenn du „Ziel erreicht“ klickst."));
  if (v.arbeitsweisen.length) ziele.push(tabelle(["Arbeitsweise", "Erreicht", "Fragen je Ziel", "Kosten je Ziel"],
    v.arbeitsweisen.map(x => [WEISE[x.modus] || x.modus, `${x.erreicht} von ${x.beendet}`, x.fragen == null ? null : zahl(x.fragen, 1), x.je_ziel == null ? null : cent(x.je_ziel)])));
  const vz = x => Math.abs(x) < 5e-6 ? "0 Cent" : `${x < 0 ? "−" : "+"}${zahl(100 * Math.abs(x), Math.abs(x) < .01 ? 3 : 2)} Cent`;
  if (v.hub) {
    const h = v.hub, allein = status.kis[h.stamm].name;
    ziele.push(el("h3", "", "Realwert des Hubs"),
      el("p", "", `${vz(h.wert)} gegenüber ${allein} allein, der günstigsten einzelnen KI. ${h.ziele === 1 ? "Ein Ziel" : `${h.ziele} Ziele`} mit „Automatisch“ kosteten ${cent(h.kosten)}, mit ${allein} allein wären es etwa ${cent(h.allein)}.`),
      tabelle(["Woher das kommt", "Beitrag zum Realwert"], [["Verteilen der Anfragen", vz(-h.teile.Verteilen)], ["Entwicklungskosten der Lernphase", vz(-h.teile.Lernphase)], ["Auswahl der KIs", vz(-h.teile.Auswahl)], ["Laufend, also ohne Entwicklungskosten", vz(h.wert + h.teile.Lernphase)]]),
      ...(h.ziele < h.urteil_ab ? [] : [el("p", "", h.wert + h.teile.Lernphase > 0 ? "Ohne Entwicklungskosten ist der Hub günstiger als jede einzelne KI." : `Bisher bringt das Verteilen keinen Vorteil: Mit ${allein} allein kämst du günstiger ans Ziel.`)]),
      el("p", "meldung", `${h.ziele < h.urteil_ab ? `Zwischenstand: Aussagekräftig wird das ab etwa ${h.urteil_ab} Zielen. ` : ""}Der Vergleich ist teilweise geschätzt, denn der andere Weg wurde nicht gegangen. Ziele mit deinem ausdrücklichen Wunsch zählen nicht mit.`));
  }
  if (v.ziele.length) {
    const t = tabelle(["Letzte Ziele", "Fragen", "Kosten", "Realwert des Hubs", "Stand"], v.ziele.map(z => [z.frage, zahl(z.runden), cent(z.kosten), z.wert == null ? null : `${vz(z.wert)}: ${z.grund}`, ""]));
    v.ziele.forEach((z, i) => {
      const s = el("select"), feld = t.rows[i + 1].cells[4]; s.setAttribute("aria-label", "Stand dieses Ziels");
      for (const [w, n] of Object.entries(STAND)) { const o = el("option", "", n); o.value = w; s.append(o); }
      s.value = z.status; s.onchange = async () => { const r = await pywebview.api.ziel_beenden(s.value, z.id); if (r.fehler) s.value = z.status; else { zeigeZiel(r.stand); zeigeVerbrauch(); } };
      feld.replaceChildren(s);
    });
    ziele.push(t, el("p", "meldung", "Aus beendeten Zielen lernt die App, wie viele Fragen eine KI in einem Bereich braucht, und wählt danach aus, wer am günstigsten ans Ziel führt."));
  }
  $("verbrauch").replaceChildren(...ziele, ...real, ...teile); if (!$("d-verbrauch").open) $("d-verbrauch").showModal();
}
$("b-verbrauch").onclick = zeigeVerbrauch;
let gestartet = false;
async function start() { if (gestartet) return; gestartet = true; await lade(); $("frage").focus(); takt(); if (!status.profil.name && !status.profil.fest_demo) zeigeProfil(); }
window.addEventListener("pywebviewready", start);
if (window.pywebview?.api?.status) start();
