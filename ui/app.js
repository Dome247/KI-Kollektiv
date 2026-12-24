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
const dollar = x => x.toLocaleString("de-DE", { minimumFractionDigits: 4, maximumFractionDigits: 4 }) + " $";
const zahl = (x, n = 0) => x.toLocaleString("de-DE", { minimumFractionDigits: n, maximumFractionDigits: n });
function messwerte(e) {
  const ca = e.geschaetzt ? "ca. " : "", s = el("span", "kosten",
    `${e.abo ? "Abo, Listenwert " : ""}${ca}${dollar(e.kosten)}, ${ca}${zahl(e.eingabe + e.ausgabe)} Tokens, ${zahl(e.sekunden, 1)} s`);
  s.title = `Gelesen: ${zahl(e.eingabe)} Tokens, davon ${zahl(e.cache)} aus dem Cache\nGeschrieben (samt Nachdenken): ${zahl(e.ausgabe)} Tokens`;
  return s;
}
function buche(x) { summe += x; $("summe").textContent = dollar(summe); }

async function lade() {
  status = await pywebview.api.status();
  $("demo").hidden = !status.demo;
  $("koepfe").replaceChildren(...KIS.map(k => {
    const an = status.aktiv.includes(k), d = el("div", an ? "" : "aus");
    d.append(el("b", "", status.kis[k].name), el("small", "", !an ? "kein Zugang" : status.demo ? "Demo" : status.kis[k].modell + (status.abo.includes(k) ? ", über Abo" : "")));
    return d;
  }));
}
function setzeLauf(an) { laeuft = an; $("senden").hidden = an; $("stopp").hidden = !an; $("stopp").disabled = false;
  document.querySelectorAll(".nachfragen, .original button, .zusammen").forEach(b => b.disabled = an); }

// Anhänge: Python liest sie nur ein. Verschickt werden sie erst mit der Frage.
let anhaenge = [];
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
  }), ...(fehler ? [el("p", "fehler", fehler)] : []));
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
  meldungskosten: e => { if (!e.abo) buche(e.kosten); },
  plan: e => {
    runde.plan.textContent = `${[e.kategorie, ...e.themen].join(", ")}. ${e.grund}`;
    for (const [k, b] of Object.entries(e.meldungen)) {
      const c = runde.karten[k], rat = e.modus === "empfehlung", dran = !rat && (k === e.lead || e.weitere.includes(k));
      c.meldung.textContent = `${b.beitrag} (Aussicht ${Math.round(b.qualitaet)} %${rat ? `, etwa ${dollar(b.kosten)}` : ""})`;
      c.rolle.textContent = dran ? "Wartet" : b.beitragen ? "Hält sich zurück" : "Hat nichts beizutragen";
      c.meldung.title = `Selbst geschätzt: ${b.eignung} %\nMit Erfahrung aus Bewertungen: ${Math.round(b.qualitaet)} %\nAbzug für Aufwand, Bonus für Neugier: ergibt Nutzen ${Math.round(b.nutzen)}`;
      if (rat && k === e.lead) { c.rolle.textContent = "Empfohlen"; c.karte.className = "beitrag lead"; }
      if (!dran) c.fuss.replaceChildren(nachfrageKnopf(k, rat ? "Jetzt fragen" : undefined));
    }
  },
  start: e => {
    const c = ziel(e), name = status.kis[e.ki].name; c.text = ""; c.inhalt.replaceChildren(); c.fuss.replaceChildren(); c.fehler.textContent = "";
    c.titel = { haupt: "Antwort", ergaenzung: "Ergänzung", pruefung: "Nach dem Lesen der anderen", gemeinsam: `Gemeinsames Ergebnis, geschrieben von ${name}` }[e.rolle];
    c.karte.className = c.basis + (["haupt", "gemeinsam"].includes(e.rolle) ? " lead" : "");
    c.rolle.textContent = e.bild ? "Bild entsteht" : e.web ? c.titel + " kommt, mit Internetsuche" : e.rolle === "pruefung" ? "Liest die anderen Beiträge" : c.titel + " kommt";
  },
  ende: e => {
    const c = ziel(e); if (!e.abo) buche(e.kosten);
    if (e.fehler) { c.rolle.textContent = "Ausgefallen"; c.fehler.textContent = e.fehler; c.karte.className = c.basis + " still"; return; }
    if (e.nichts) { c.rolle.textContent = e.rolle === "pruefung" ? "Hat gelesen, nichts zu berichtigen" : "Hat nichts zu ergänzen"; c.inhalt.replaceChildren(); c.karte.className = c.basis + " still"; }
    else { c.rolle.textContent = c.titel + (e.abgebrochen ? " (abgebrochen)" : ""); c.text = e.text ?? c.text; markdown(c.inhalt, c.text);
      for (const n of e.bilder || []) c.inhalt.append(bildfeld(n)); for (const d of e.dateien || []) c.inhalt.append(dateifeld(d)); }
    if (!["pruefung", "gemeinsam"].includes(e.rolle) && !e.nichts) c.beitrag = true;
    c.fuss.replaceChildren(messwerte(e));
    if (e.id) c.fuss.append(bewertung(e.id));
  },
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
  setzeLauf(true); neueRunde(frage);
  const r = await pywebview.api.fragen(frage, document.querySelector("[name=modus]:checked").value, $("tiefe").value, $("frueher").checked);
  if (r.fehler) { runde.plan.textContent = r.fehler; setzeLauf(false); } else { $("frage").value = ""; anhaenge = []; zeigeAnhaenge(); }
};
$("frage").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("eingabe").requestSubmit(); } };
$("stopp").onclick = () => { $("stopp").disabled = true; pywebview.api.stoppen(); };
function leeren() { $("verlauf").replaceChildren(Object.assign(el("p", "", "Neues Gespräch. Was möchtest du wissen?"), { id: "leer" })); }
$("b-neu").onclick = async () => { if (!laeuft && !(await pywebview.api.neu()).fehler) { leeren(); anhaenge = []; zeigeAnhaenge(); } };
const ABOTEXT = { fehlt: "ist noch nicht installiert", abgemeldet: "ist nicht angemeldet", bereit: "ist angemeldet" };
// Nur sichtbar, wenn die optionale Erweiterung kollektiv/abo.py vorhanden ist.
function aboZeile(k) {
  const z = el("div", "abo"), l = el("label", "", "Über mein Abo"), c = el("input"), s = el("span", "", "wird geprüft"), b = el("button", "", "Anmelden");
  c.type = "checkbox"; c.id = "abo-" + k; c.checked = status.abo.includes(k); l.prepend(c); s.id = "abostatus-" + k;
  b.type = "button"; b.id = "login-" + k; b.disabled = true;
  b.onclick = async () => { const r = await pywebview.api.anmelden(k); s.textContent = r.fehler || "Melde dich im Browser an und öffne danach die Einstellungen neu."; };
  z.append(l, s, b); return z;
}
async function zeigeAboStatus() {
  const st = await pywebview.api.abo_status();
  for (const [k, w] of Object.entries(st)) if ($("abostatus-" + k)) {
    $("abostatus-" + k).textContent = `${status.werkzeug[k]} ${ABOTEXT[w]}`;
    $("login-" + k).disabled = w === "fehlt"; $("login-" + k).textContent = w === "bereit" ? "Neu anmelden" : "Anmelden";
    if (w === "fehlt" && !$("abo-" + k).checked) $("abo-" + k).disabled = true;
  }
}
$("b-einst").onclick = () => {
  $("einst-fehler").textContent = "";
  $("felder").replaceChildren(...KIS.map(k => {
    const da = status.schluessel.includes(k), f = el("div", "feld"), l = el("label", "", status.kis[k].name), i = el("input");
    i.type = "password"; i.id = "key-" + k; l.htmlFor = i.id; i.autocomplete = "off"; i.placeholder = da ? "gespeichert" : "Schlüssel einfügen";
    const x = el("button", "", "Entfernen"); x.type = "button"; x.disabled = !da;
    x.onclick = () => { i.dataset.weg = "1"; i.value = ""; i.placeholder = "wird beim Speichern entfernt"; };
    f.append(l, i, x);
    if (status.werkzeug[k]) f.append(aboZeile(k));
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
  const zeile = (name, w) => [name, w.bewertet ? `${w.hilfreich} von ${w.bewertet}` : "–", `${w.selbst} %`, dollar(w.kosten), w.tokens == null ? null : zahl(w.tokens), w.sekunden == null ? null : `${zahl(w.sekunden, 1)} s`];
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
  if (g.paket?.werte.length) {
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
$("b-verbrauch").onclick = async () => {
  const v = await pywebview.api.verbrauch(), namen = KIS.map(k => status.kis[k].name), w = f => KIS.map(k => v.ki[k] ? f(v.ki[k]) : null);
  const preis = k => `${zahl(v.preise[k].eingabe, 2)} / ${zahl(v.preise[k].ausgabe, 2)} $`;
  const teile = [tabelle(["Durchschnitt pro Antwort", ...namen], [
    ["Antworten bisher", ...w(x => zahl(x.n))],
    ["Tokens gelesen", ...w(x => zahl(x.eingabe))],
    ["Tokens geschrieben, samt Nachdenken", ...w(x => zahl(x.ausgabe))],
    ["Kosten", ...w(x => dollar(x.kosten))],
    ["Anteil fürs Schreiben", ...w(x => `${x.schreibanteil} %`)],
    ["Antwortzeit", ...w(x => `${zahl(x.sekunden, 1)} s`)],
    ["Kosten je hilfreicher Antwort", ...w(x => x.je_hilfreich == null ? null : dollar(x.je_hilfreich))],
    ["Listenpreis je 1 Mio. Tokens, Lesen / Schreiben", ...KIS.map(preis)]])];
  const bereiche = [...new Set(v.bereich.map(x => x.kategorie))].sort();
  if (bereiche.length) teile.push(el("h3", "", "Nach Aufgabe: geschriebene Tokens und Kosten"), tabelle(["Bereich", ...namen],
    bereiche.map(b => [b, ...KIS.map(k => { const x = v.bereich.find(y => y.ki === k && y.kategorie === b); return x ? `${zahl(x.ausgabe)}, ${dollar(x.kosten)}` : null; })])));
  if (v.gesamt) teile.push(el("p", "", `Abstimmung untereinander: ${dollar(v.abstimmung)} von insgesamt ${dollar(v.gesamt)} (${zahl(100 * v.abstimmung / v.gesamt, 1)} %).`));
  if (status.abo.length) teile.push(el("p", "", "Bei Zugang über ein Abo steht hier der Listenwert der API. Bezahlt wird er nicht extra."));
  $("verbrauch").replaceChildren(...teile); $("d-verbrauch").showModal();
};
let gestartet = false;
async function start() { if (gestartet) return; gestartet = true; await lade(); $("frage").focus(); takt(); }
window.addEventListener("pywebviewready", start);
if (window.pywebview?.api?.status) start();
