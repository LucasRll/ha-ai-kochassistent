// ES-Modul: läuft automatisch im strict mode und legt keine globalen Variablen an.
// Alle Pfade relativ, damit es hinter dem Home-Assistant-Ingress funktioniert.
const $ = (id) => document.getElementById(id);

const state = {
  time: "30",
  servings: 2,
  mode: "pantry",
  kind: "any",
  taste: "any",
  suggestions: [],
  prefsOfSuggestions: null,
  wakeLock: null,
  tandoor: false,
  shopping: false,
  current: null, // { recipe, description, own }
};

// ---------- kleine Helfer ----------
const isSafeUrl = (url) => typeof url === "string" && /^https?:\/\//i.test(url);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "href" && !isSafeUrl(v)) continue; // nur http(s)-Links, nie javascript: o. Ä.
    else node.setAttribute(k, v);
  }
  // Externe Links: kein Zugriff auf dieses Fenster, keine Ingress-URL (mit Token) als Referrer
  if (tag === "a" && attrs.target === "_blank") node.setAttribute("rel", "noopener noreferrer");
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
const show = (node, on = true) => node.classList.toggle("hidden", !on);

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: options.body ? { "Content-Type": "application/json" } : {},
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch { /* kein JSON im Fehlerfall */ }
  if (!res.ok) throw new Error(data.error || `Fehler ${res.status}`);
  return data;
}

function loadPrefs() {
  try {
    const p = JSON.parse(localStorage.getItem("koch-prefs") || "{}");
    if (p.time) state.time = p.time;
    if (p.servings) state.servings = p.servings;
    if (p.mode) state.mode = p.mode;
    if (p.kind) state.kind = p.kind;
    if (p.taste) state.taste = p.taste;
  } catch { /* Speicher nicht verfügbar */ }
}
function savePrefs() {
  try {
    localStorage.setItem("koch-prefs", JSON.stringify({ time: state.time, servings: state.servings, mode: state.mode,
      kind: state.kind, taste: state.taste }));
  } catch { /* egal */ }
}

// ---------- Vorrat ----------
function renderPantry(items) {
  const list = $("pantry");
  list.replaceChildren(...items.map((p) =>
    el("li", {}, p.name,
      el("button", { type: "button", "aria-label": `${p.name} entfernen`, onclick: () => removeItem(p.id) }, "×"))));
  show($("pantry-empty"), items.length === 0);
  show($("clear-pantry"), items.length > 0);
  $("go").disabled = items.length === 0;
}

async function addItems(e) {
  e.preventDefault();
  closeAc();
  const input = $("add-input");
  const name = input.value.trim();
  if (!name) return;
  try {
    const data = await api("api/pantry", { method: "POST", body: { name } });
    input.value = "";
    show($("scan-info"), false);
    renderPantry(data.pantry);
  } catch (err) { showError(err.message); }
  input.focus();
}

async function removeItem(id) {
  try { renderPantry((await api(`api/pantry/${encodeURIComponent(id)}`, { method: "DELETE" })).pantry); }
  catch (err) { showError(err.message); }
}

let clearTimer = null;
async function clearPantry() {
  const btn = $("clear-pantry");
  if (!btn.classList.contains("confirm")) {
    btn.classList.add("confirm");
    btn.textContent = "Wirklich alle löschen?";
    clearTimer = setTimeout(resetClear, 4000);
    return;
  }
  resetClear();
  try { renderPantry((await api("api/pantry", { method: "DELETE" })).pantry); }
  catch (err) { showError(err.message); }
}
function resetClear() {
  clearTimeout(clearTimer);
  const btn = $("clear-pantry");
  btn.classList.remove("confirm");
  btn.textContent = "Alle löschen";
}

// ---------- Autovervollständigung ----------
const ac = { items: [], active: -1, seq: 0, timer: null };
const SOURCE_LABEL = { history: "schon genutzt", tandoor: "Tandoor", builtin: "" };

function currentSegment() {
  const v = $("add-input").value;
  return v.slice(v.lastIndexOf(",") + 1).trim();
}

function onAcInput() {
  clearTimeout(ac.timer);
  const q = currentSegment();
  if (!q) {
    closeAc();
    return;
  }
  ac.timer = setTimeout(() => fetchAc(q), 120);
}

async function fetchAc(q) {
  const seq = ++ac.seq;
  try {
    const data = await api(`api/ingredients?q=${encodeURIComponent(q)}`);
    if (seq !== ac.seq || currentSegment() !== q) return; // veraltete Antwort
    renderAc(data.suggestions || [], q);
  } catch { closeAc(); }
}

function highlight(name, q) {
  const i = name.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return [name];
  return [name.slice(0, i), el("mark", {}, name.slice(i, i + q.length)), name.slice(i + q.length)];
}

function renderAc(items, q) {
  ac.items = items;
  ac.active = -1;
  const list = $("ac-list");
  list.replaceChildren(...items.map((it, idx) => {
    const li = el("li", { role: "option", id: `ac-${idx}` },
      el("span", {}, highlight(it.name, q)),
      SOURCE_LABEL[it.source] ? el("span", { class: "ac-src" }, SOURCE_LABEL[it.source]) : null);
    // pointerdown statt click: Fokus bleibt im Eingabefeld, Tastatur bleibt offen
    li.addEventListener("pointerdown", (e) => { e.preventDefault(); pickAc(idx); });
    return li;
  }));
  show(list, items.length > 0);
  $("add-input").setAttribute("aria-expanded", items.length > 0 ? "true" : "false");
}

function closeAc() {
  ac.items = [];
  ac.active = -1;
  ac.seq++;
  show($("ac-list"), false);
  $("add-input").setAttribute("aria-expanded", "false");
}

function moveAc(delta) {
  if (!ac.items.length) return;
  ac.active = (ac.active + delta + ac.items.length) % ac.items.length;
  [...$("ac-list").children].forEach((li, i) => li.classList.toggle("active", i === ac.active));
  $("ac-list").children[ac.active].scrollIntoView({ block: "nearest" });
  $("add-input").setAttribute("aria-activedescendant", `ac-${ac.active}`);
}

function pickAc(idx) {
  const it = ac.items[idx];
  if (!it) return;
  const input = $("add-input");
  const v = input.value;
  const cut = v.lastIndexOf(",");
  input.value = (cut >= 0 ? v.slice(0, cut + 1) + " " : "") + it.name;
  closeAc();
  $("add-form").requestSubmit();
}

function onAcKey(e) {
  if ($("ac-list").classList.contains("hidden")) return;
  if (e.key === "ArrowDown") { e.preventDefault(); moveAc(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveAc(-1); }
  else if (e.key === "Enter" && ac.active >= 0) { e.preventDefault(); pickAc(ac.active); }
  else if (e.key === "Escape") { closeAc(); }
}

// ---------- Barcode-Scanner ----------
// Live-Kamerabild. Erkennung mit der eingebauten Browser-Funktion, wo es sie gibt (z. B. Chrome auf Android),
// sonst mit der lokal mitgelieferten Bibliothek zxing-wasm (z. B. iPhone).
const scan = { session: 0, stream: null, timer: null, decode: null, zxing: null };
const NATIVE_FORMATS = ["ean_13", "ean_8", "upc_a", "upc_e"];
const VEGAN_TEXT = {
  vegan: "vegan",
  "non-vegan": "laut Open Food Facts nicht vegan",
  maybe: "laut Open Food Facts möglicherweise nicht vegan",
  unknown: "Vegan-Status unbekannt",
};

async function nativeDecoder() {
  if (!("BarcodeDetector" in window)) return null;
  try {
    const supported = await window.BarcodeDetector.getSupportedFormats();
    const formats = NATIVE_FORMATS.filter((f) => supported.includes(f));
    if (!formats.length) return null;
    const detector = new window.BarcodeDetector({ formats });
    return async (video) => (await detector.detect(video))[0]?.rawValue || null;
  } catch {
    return null;
  }
}

async function zxingDecoder() {
  if (!scan.zxing) {
    // Erst beim ersten Scan laden (ca. 1 MB WebAssembly), danach aus dem Browser-Cache
    const mod = await import("./vendor/zxing/es/reader/index.js");
    const wasmUrl = new URL("./vendor/zxing/zxing_reader.wasm", import.meta.url).href;
    await mod.prepareZXingModule({
      overrides: { locateFile: (path, prefix) => (path.endsWith(".wasm") ? wasmUrl : prefix + path) },
      fireImmediately: true,
    });
    scan.zxing = mod;
  }
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  return async (video) => {
    const w = video.videoWidth;
    const h = video.videoHeight;
    if (!w || !h) return null;
    // Nur den mittleren Bereich auswerten, in dem der Rahmen liegt – deutlich schneller
    const cw = Math.round(w * 0.9);
    const ch = Math.round(h * 0.6);
    canvas.width = cw;
    canvas.height = ch;
    ctx.drawImage(video, (w - cw) / 2, (h - ch) / 2, cw, ch, 0, 0, cw, ch);
    const results = await scan.zxing.readBarcodes(ctx.getImageData(0, 0, cw, ch),
      { formats: ["EANUPC"], tryHarder: true, maxNumberOfSymbols: 1 });
    const hit = results.find((r) => r.isValid);
    return hit ? hit.text : null;
  };
}

function stopCamera() {
  clearTimeout(scan.timer);
  if (scan.stream) scan.stream.getTracks().forEach((t) => t.stop());
  scan.stream = null;
  $("scan-video").srcObject = null;
}

function closeScanner() {
  scan.session += 1; // laufende Starts und Erkennungen abbrechen
  stopCamera();
  show($("scanner"), false);
}

async function openScanner() {
  const session = ++scan.session;
  const status = $("scan-status");
  closeAc();
  show($("scanner"));
  status.textContent = "Kamera wird gestartet …";
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    status.textContent = "Die Kamera funktioniert nur über eine https-Adresse, z. B. die Nabu-Casa-Adresse. "
      + "Über http://… blockiert der Browser sie.";
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
    });
  } catch (err) {
    if (session !== scan.session) return;
    status.textContent = err.name === "NotAllowedError"
      ? "Kein Zugriff auf die Kamera. Bitte die Kamera für Home Assistant bzw. den Browser erlauben."
      : `Die Kamera ist nicht verfügbar (${err.name}).`;
    return;
  }
  if (session !== scan.session) { // inzwischen abgebrochen
    stream.getTracks().forEach((t) => t.stop());
    return;
  }
  scan.stream = stream;
  const video = $("scan-video");
  video.srcObject = stream;
  try { await video.play(); } catch { /* startet trotzdem, sobald Bilder kommen */ }

  try {
    scan.decode = scan.decode || await nativeDecoder() || await zxingDecoder();
  } catch {
    if (session === scan.session) status.textContent = "Die Barcode-Erkennung konnte nicht geladen werden.";
    return;
  }
  if (session !== scan.session) return;
  status.textContent = "Barcode in den Rahmen halten";

  const tick = async () => {
    if (session !== scan.session) return;
    let code = null;
    try { code = await scan.decode(video); } catch { /* einzelnes Bild nicht lesbar */ }
    if (session !== scan.session) return;
    if (code) {
      if (navigator.vibrate) navigator.vibrate(60);
      closeScanner();
      lookupBarcode(code);
    } else {
      scan.timer = setTimeout(tick, 120);
    }
  };
  tick();
}

async function lookupBarcode(code) {
  const info = $("scan-info");
  const input = $("add-input");
  info.classList.remove("warn");
  info.textContent = `Barcode ${code} erkannt – suche Produkt …`;
  show(info);
  try {
    const p = await api(`api/barcode/${encodeURIComponent(code)}`);
    if (!p.found) {
      info.textContent = `Das Produkt (${code}) ist nicht in Open Food Facts. Bitte den Namen eintippen.`;
      input.focus();
      return;
    }
    input.value = p.suggestion;
    input.focus();
    const details = [p.product_name !== p.suggestion ? p.product_name : null, p.brand, p.quantity]
      .filter(Boolean).join(" · ");
    info.textContent = `${details ? `${details} – ` : ""}${VEGAN_TEXT[p.vegan] || VEGAN_TEXT.unknown}. `
      + "Namen prüfen und mit + hinzufügen.";
    info.classList.toggle("warn", p.vegan === "non-vegan" || p.vegan === "maybe");
  } catch (err) {
    info.textContent = err.message;
    info.classList.add("warn");
  }
}

// ---------- Wünsche ----------
function setupSegmented(id, key) {
  const root = $(id);
  const update = () => root.querySelectorAll("button").forEach((b) => {
    const active = b.dataset.value === state[key];
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  });
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    state[key] = b.dataset.value;
    update();
    savePrefs();
    updateHints();
  });
  update();
}
function updateHints() {
  show($("time-hint"), state.kind === "bake" && ["20", "30", "45"].includes(state.time));
}
function setServings(n) {
  state.servings = Math.max(1, Math.min(12, n));
  $("serv-value").textContent = state.servings;
  savePrefs();
}

// ---------- Vorschläge ----------
const loadingTexts = [
  "Claude recherchiert Rezepte …",
  "Durchsucht vegane Rezeptseiten …",
  "Gleicht mit eurem Vorrat ab …",
  "Wählt abwechslungsreiche Gerichte aus …",
];
let loadingInterval = null;

async function getSuggestions() {
  hideError();
  show($("results"), false);
  show($("loading"));
  $("go").disabled = true;
  let i = 0;
  $("loading-text").textContent = loadingTexts[0];
  loadingInterval = setInterval(() => {
    i = (i + 1) % loadingTexts.length;
    $("loading-text").textContent = loadingTexts[i];
  }, 6000);
  const prefs = { time: state.time, servings: state.servings, mode: state.mode, kind: state.kind, taste: state.taste };
  const avoid = state.tandoor ? await searchOwn(prefs) : [];
  try {
    const data = await api("api/suggestions", { method: "POST", body: { ...prefs, avoid } });
    state.suggestions = data.suggestions;
    state.prefsOfSuggestions = { servings: prefs.servings, mode: prefs.mode };
    renderSuggestions();
    document.querySelector("#results .section-title").textContent = "Vorschläge";
    $("results").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showError(err.message);
  } finally {
    clearInterval(loadingInterval);
    show($("loading"), false);
    $("go").disabled = $("pantry").children.length === 0;
  }
}

// Eigene Sammlung in Tandoor durchsuchen (schnell, kostenlos). Gibt die Namen der Treffer zurück.
async function searchOwn(prefs) {
  show($("own"));
  show($("own-note"), false);
  $("own-cards").replaceChildren(el("div", { class: "mini-loading" }, el("div", { class: "spinner" }), "Durchsuche Tandoor …"));
  try {
    const data = await api("api/tandoor/search", { method: "POST", body: prefs });
    renderOwn(data.recipes || []);
    return (data.recipes || []).map((r) => r.title);
  } catch (err) {
    $("own-cards").replaceChildren();
    $("own-note").textContent = `Tandoor: ${err.message}`;
    show($("own-note"));
    return [];
  }
}

function renderOwn(recipes) {
  const total = $("pantry").children.length;
  const cards = recipes.map((r) =>
    el("button", { class: "suggestion", type: "button", onclick: () => openOwnRecipe(r) },
      el("h3", {}, r.title),
      r.description ? el("p", {}, r.description) : null,
      el("div", { class: "meta" },
        el("span", { class: "tag own" }, `${r.matched.length} von ${total} Zutaten`),
        r.time_minutes ? el("span", { class: "tag" }, `${r.time_minutes} min`) : null,
        el("span", { class: "tag" }, "Tandoor"))));
  $("own-cards").replaceChildren(...cards);
  if (!cards.length) {
    $("own-note").textContent = "Kein passendes Rezept in Tandoor gefunden.";
    show($("own-note"));
  }
}

// Kleines Buch-Icon mit Haken: Rezept wurde schon geschrieben und liegt im Cache
function cachedBadge() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "icon");
  for (const d of ["M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z", "M5 19.5A1.5 1.5 0 0 0 6.5 21H19",
                   "M9 10.5l2 2 4-4"]) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return el("span", { class: "tag cached", title: "Das Rezept wurde schon geschrieben und öffnet sich sofort, ohne Kosten." },
    svg, "Rezept vorhanden");
}

function renderSuggestions() {
  const cards = state.suggestions.map((s) =>
    el("button", { class: "suggestion", type: "button", onclick: () => openRecipe(s) },
      el("h3", {}, s.title),
      el("p", {}, s.description),
      el("div", { class: "meta" },
        s.cached ? cachedBadge() : null,
        s.time_minutes ? el("span", { class: "tag" }, `${s.time_minutes} min`) : null,
        s.difficulty ? el("span", { class: "tag" }, s.difficulty) : null,
        s.source_name ? el("span", { class: "tag" }, s.source_name) : null,
        ...(s.missing_ingredients || []).map((m) => el("span", { class: "tag buy" }, `+ ${m}`)))));
  $("cards").replaceChildren(...cards);
  show($("results"), cards.length > 0);
}

// ---------- Rezept ----------
// Jede geöffnete Rezeptansicht bekommt eine Nummer. Antworten für eine nicht mehr aktuelle Ansicht
// (zweimal schnell getippt oder schon zurückgegangen) werden verworfen.
let recipeView = 0;
const isCurrentView = (token) => token === recipeView && !$("view-recipe").classList.contains("hidden");

function startRecipeView() {
  recipeView += 1;
  show($("view-home"), false);
  show($("view-recipe"));
  show($("recipe-error"), false);
  show($("recipe-actions"), false);
  $("recipe").replaceChildren();
  show($("recipe-loading"));
  state.current = null;
  window.scrollTo(0, 0);
  return recipeView;
}

async function openRecipe(s, refresh = false) {
  const token = startRecipeView();
  const prefs = state.prefsOfSuggestions || { servings: state.servings, mode: state.mode };
  const { cached: _cached, ...suggestion } = s; // Anzeige-Markierung nicht an Claude schicken
  try {
    const data = await api("api/recipe", { method: "POST", body: { suggestion, ...prefs, refresh } });
    if (!s.cached) { s.cached = true; renderSuggestions(); }
    if (!isCurrentView(token)) return;
    state.current = { recipe: data.recipe, description: s.description || "", own: false };
    renderRecipe(data.recipe);
    if (data.cached_at) {
      const when = new Date(data.cached_at * 1000).toLocaleString("de-DE",
        { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
      $("recipe").querySelector(".meta").after(
        el("p", { class: "hint cache-note" }, `Gespeicherte Version vom ${when} · `,
          el("button", { class: "link inline", type: "button", onclick: () => openRecipe(s, true) }, "neu erstellen")));
    }
    if (state.tandoor) {
      const btn = $("save-tandoor");
      btn.disabled = false;
      btn.textContent = "In Tandoor speichern";
      show(btn);
      $("save-status").replaceChildren();
      show($("recipe-actions"));
    }
    keepAwake();
  } catch (err) {
    if (!isCurrentView(token)) return;
    $("recipe-error").textContent = err.message;
    show($("recipe-error"));
  } finally {
    if (token === recipeView) show($("recipe-loading"), false);
  }
}

async function openOwnRecipe(r) {
  const token = startRecipeView();
  try {
    const data = await api(`api/tandoor/recipe/${encodeURIComponent(r.id)}`);
    if (!isCurrentView(token)) return;
    state.current = { recipe: data.recipe, own: true };
    renderRecipe(data.recipe);
    show($("save-tandoor"), false);
    $("save-status").replaceChildren(el("a", { href: data.recipe.tandoor_url, target: "_blank" }, "In Tandoor öffnen"));
    show($("recipe-actions"));
    keepAwake();
  } catch (err) {
    if (!isCurrentView(token)) return;
    $("recipe-error").textContent = err.message;
    show($("recipe-error"));
  } finally {
    if (token === recipeView) show($("recipe-loading"), false);
  }
}

async function saveToTandoor() {
  if (!state.current || state.current.own) return;
  const btn = $("save-tandoor");
  btn.disabled = true;
  btn.textContent = "Speichere …";
  $("save-status").replaceChildren();
  try {
    const res = await api("api/tandoor/save", { method: "POST",
      body: { recipe: state.current.recipe, description: state.current.description } });
    btn.textContent = res.duplicate ? "Schon in Tandoor vorhanden" : "In Tandoor gespeichert ✓";
    $("save-status").replaceChildren(el("a", { href: res.url, target: "_blank" }, "In Tandoor öffnen"));
  } catch (err) {
    btn.disabled = false;
    btn.textContent = "In Tandoor speichern";
    $("save-status").textContent = err.message;
  }
}

// Button: fehlende Zutaten auf die eingestellte Home-Assistant-To-do-Liste setzen
function shoppingButton(r) {
  const missing = r.ingredients.filter((i) => !i.have);
  if (!state.shopping || !missing.length) return null;
  const status = el("p", { class: "hint shop-status", "aria-live": "polite" });
  const btn = el("button", { class: "btn-secondary shop-btn", type: "button" },
    `Fehlende Zutaten auf die Einkaufsliste (${missing.length})`);
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = "Wird eingetragen …";
    status.textContent = "";
    try {
      const res = await api("api/shopping", { method: "POST",
        body: { recipe_title: r.title, items: missing.map((i) => ({ name: i.name, amount: i.amount })) } });
      const parts = [];
      if (res.added.length) parts.push(`Hinzugefügt: ${res.added.join(", ")}`);
      if (res.skipped.length) parts.push(`Stand schon drauf: ${res.skipped.join(", ")}`);
      btn.textContent = res.added.length ? "Auf der Einkaufsliste ✓" : "Alles stand schon auf der Liste";
      status.textContent = parts.join(" · ");
    } catch (err) {
      btn.disabled = false;
      btn.textContent = `Fehlende Zutaten auf die Einkaufsliste (${missing.length})`;
      status.textContent = err.message;
    }
  });
  return el("div", { class: "shop" }, btn, status);
}

function renderRecipe(r) {
  const steps = r.steps.map((s) => {
    const li = el("li", {}, s.text, s.minutes ? el("span", { class: "dur" }, `ca. ${s.minutes} min`) : null);
    li.addEventListener("click", () => li.classList.toggle("done"));
    return li;
  });
  $("recipe").replaceChildren(
    el("h1", {}, r.title),
    el("div", { class: "meta" },
      r.servings ? el("span", { class: "tag" }, `${r.servings} Portion${r.servings === 1 ? "" : "en"}`) : null,
      r.time_minutes ? el("span", { class: "tag" }, `${r.time_minutes} min`) : null),
    el("div", { class: "card" },
      el("h2", {}, "Zutaten"),
      el("ul", { class: "ingredients" }, r.ingredients.map((i) =>
        el("li", {}, el("span", { class: "amount" }, i.amount), el("span", {}, i.name),
          i.have ? null : el("span", { class: "buy" }, "kaufen")))),
      shoppingButton(r)),
    el("div", { class: "card" },
      el("h2", {}, "Zubereitung"),
      el("p", { class: "hint" }, "Tippe einen Schritt an, wenn er erledigt ist."),
      el("ol", { class: "steps" }, steps)),
    r.tips && r.tips.length ? el("div", { class: "card" },
      el("h2", {}, "Tipps"), el("ul", { class: "tips" }, r.tips.map((t) => el("li", {}, t)))) : null,
    r.source_url ? el("p", { class: "source hint" }, "Quelle: ",
      el("a", { href: r.source_url, target: "_blank" }, r.source_name || r.source_url)) : null,
  );
}

function backToHome() {
  recipeView += 1; // laufende Rezept-Anfragen nicht mehr anzeigen
  releaseWake();
  show($("view-recipe"), false);
  show($("view-home"));
  const anchor = !$("own").classList.contains("hidden") ? $("own") : $("results");
  if (state.suggestions.length || !$("own").classList.contains("hidden")) anchor.scrollIntoView({ block: "start" });
}

// Bildschirm beim Kochen anlassen (wo der Browser es unterstützt)
async function keepAwake() {
  try {
    if ("wakeLock" in navigator) state.wakeLock = await navigator.wakeLock.request("screen");
  } catch { /* nicht unterstützt */ }
}
function releaseWake() {
  try { if (state.wakeLock) state.wakeLock.release(); } catch { /* egal */ }
  state.wakeLock = null;
}
document.addEventListener("visibilitychange", () => {
  // Kamera nie im Hintergrund weiterlaufen lassen
  if (document.visibilityState === "hidden" && !$("scanner").classList.contains("hidden")) closeScanner();
  if (document.visibilityState === "visible" && state.wakeLock && !$("view-recipe").classList.contains("hidden")) keepAwake();
});

// ---------- Meldungen ----------
function showError(msg) { $("error").textContent = msg; show($("error")); }
function hideError() { show($("error"), false); }

// ---------- Start ----------
async function init() {
  loadPrefs();
  setupSegmented("seg-time", "time");
  setupSegmented("seg-mode", "mode");
  setupSegmented("seg-kind", "kind");
  setupSegmented("seg-taste", "taste");
  updateHints();
  setServings(state.servings);
  $("serv-minus").addEventListener("click", () => setServings(state.servings - 1));
  $("serv-plus").addEventListener("click", () => setServings(state.servings + 1));
  $("add-form").addEventListener("submit", addItems);
  $("add-input").addEventListener("input", onAcInput);
  $("add-input").addEventListener("keydown", onAcKey);
  $("add-input").addEventListener("blur", () => setTimeout(closeAc, 150));
  $("scan-open").addEventListener("click", openScanner);
  $("scan-close").addEventListener("click", closeScanner);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("scanner").classList.contains("hidden")) closeScanner();
  });
  $("clear-pantry").addEventListener("click", clearPantry);
  $("go").addEventListener("click", getSuggestions);
  $("back").addEventListener("click", backToHome);
  $("save-tandoor").addEventListener("click", saveToTandoor);

  try {
    const [status, pantry, last] = await Promise.all([api("api/status"), api("api/pantry"), api("api/last")]);
    if (!status.configured) {
      $("banner").textContent = "Es ist noch kein Claude API-Key eingetragen. Bitte in Home Assistant unter Einstellungen → Apps → Kochassistent → Konfiguration ergänzen.";
      show($("banner"));
    }
    state.tandoor = !!status.tandoor;
    state.shopping = !!status.shopping;
    if (status.basics) $("basics").textContent = `Immer vorhanden: ${status.basics}`;
    renderPantry(pantry.pantry);
    if (last.last && last.last.suggestions) {
      state.suggestions = last.last.suggestions;
      const p = last.last.prefs || {};
      state.prefsOfSuggestions = { servings: p.servings || state.servings, mode: p.mode || state.mode };
      renderSuggestions();
      document.querySelector("#results .section-title").textContent = "Letzte Vorschläge";
    }
  } catch (err) {
    showError(`Verbindung zur App fehlgeschlagen: ${err.message}`);
  }
}

init();
