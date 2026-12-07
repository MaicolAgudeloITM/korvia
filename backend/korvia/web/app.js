const $ = (id) => document.getElementById(id);
const state = {
  token: localStorage.getItem("korvia_token") || "",
  me: null,
  tenantId: "",
  spaceId: "",
  role: "",
};

const ACTIONS = {
  registro: "Creó la empresa",
  inicio_sesion: "Entró",
  cierre_sesion: "Salió",
  crear_empresa: "Creó una empresa",
  invitar_miembro: "Invitó a una persona",
  crear_espacio: "Creó un área",
  subir_documento: "Subió un documento",
  cambiar_metadata: "Cambió datos de un documento",
  ocultar_documento: "Ocultó un documento",
  restaurar_documento: "Restauró un documento",
  reindexar: "Actualizó la búsqueda",
  pregunta: "Hizo una pregunta",
  crear_agente: "Creó un agente",
  ejecutar_agente: "Ejecutó un agente",
  sincronizar: "Sincronizó archivos",
};

let toastTimer = 0;

/** Muestra un aviso; `action` añade un botón, por ejemplo "Deshacer". */
function notify(text, error = false, action = null) {
  const box = $("mensaje");
  window.clearTimeout(toastTimer);
  clear(box);
  box.classList.toggle("error", Boolean(error));
  if (!text) return;
  add(box, "span", text);
  if (action) {
    button(box, action.label, "", () => {
      notify("");
      return action.run();
    });
  }
  toastTimer = window.setTimeout(() => clear(box), action ? 9000 : 6000);
}

function add(parent, tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (className) element.className = className;
  parent.appendChild(element);
  return element;
}

function clear(node) {
  node.replaceChildren();
}

function empty(parent, title, text) {
  const box = add(parent, "div", null, "empty");
  add(box, "strong", title);
  add(box, "span", text);
}

function detailText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map(detailText).join("; ");
  if (detail && typeof detail === "object") {
    if (typeof detail.msg === "string") {
      const parts = Array.isArray(detail.loc) ? detail.loc.filter((part) => part !== "body") : [];
      const field = parts.length ? `${parts.join(".")}: ` : "";
      return field + detail.msg;
    }
    if (detail.detail !== undefined) return detailText(detail.detail);
    return Object.entries(detail).map(([key, value]) => `${key}: ${detailText(value)}`).join("; ");
  }
  return String(detail ?? "");
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) {
    // Sesión vencida: volver a la pantalla de entrada.
    if (response.status === 401 && headers.Authorization) showLogin();
    throw new Error(detailText(data && data.detail) || `No se pudo completar la acción (${response.status}).`);
  }
  return data;
}

async function run(action) {
  try {
    await action();
  } catch (error) {
    notify(error.message, true);
  }
}

// Bloquea el botón mientras trabaja, para no enviar dos veces.
async function busy(control, action) {
  if (control.disabled) return;
  control.disabled = true;
  control.classList.add("busy");
  try {
    await run(action);
  } finally {
    control.disabled = false;
    control.classList.remove("busy");
  }
}

function button(parent, label, className, action) {
  const control = add(parent, "button", label, `small ${className}`.trim());
  control.type = "button";
  control.onclick = () => busy(control, action);
  return control;
}

function onSubmit(formId, action) {
  $(formId).addEventListener("submit", (event) => {
    event.preventDefault();
    busy(event.target.querySelector('button[type="submit"]'), action);
  });
}

// La base puede devolver fechas sin zona; siempre están en hora universal.
function formatDate(value) {
  const zoned = /(Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`;
  return new Date(zoned).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" });
}

const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;
const tenantPath = () => `/api/tenants/${encodeURIComponent(state.tenantId)}`;
const spacePath = () => `${tenantPath()}/spaces/${encodeURIComponent(state.spaceId)}`;
const canWrite = () => state.role === "owner" || state.role === "admin";

function fileBadge(parent, filename) {
  const extension = filename.split(".").pop().toLowerCase();
  const kinds = {
    pdf: ["pdf"], word: ["docx", "odt", "rtf"], sheet: ["xlsx", "ods", "csv", "tsv"],
    slides: ["pptx", "odp"], image: ["png", "jpg", "jpeg", "webp", "tif", "tiff", "bmp"],
  };
  const badge = add(parent, "span", extension.toUpperCase().slice(0, 4), "filetype");
  badge.dataset.kind = Object.keys(kinds).find((kind) => kinds[kind].includes(extension)) || "text";
}

const COMMON = new Set("al como con cada cual cuando cuanto de del donde el en es la las lo los para por que quien se su un una y".split(" "));
// Compara palabras sin tildes y sin diferenciar singular de plural, como la búsqueda.
function stem(word) {
  let value = word.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  ["s", "e"].forEach((ending) => {
    if (value.length > 3 && value.endsWith(ending)) value = value.slice(0, -1);
  });
  return value;
}

/** Escribe el texto resaltando las palabras que se preguntaron. */
function highlight(parent, tag, text, query, className) {
  const element = add(parent, tag, null, className);
  const terms = new Set((query.match(/[\p{L}\p{N}]+/gu) || []).map(stem).filter((term) => !COMMON.has(term)));
  text.split(/([\p{L}\p{M}\p{N}]+)/u).forEach((part) => {
    if (part && terms.has(stem(part))) add(element, "mark", part);
    else element.append(part);
  });
  return element;
}

function placesText(places) {
  if (places.length > 3) return `${places[0]} a ${places[places.length - 1]}`;
  return places.join(", ");
}

/** Un fragmento citado: de qué archivo salió, dónde está y qué dice. */
function renderQuote(parent, quote, query) {
  const figure = add(parent, "figure", null, "quote");
  const caption = add(figure, "figcaption");
  fileBadge(caption, quote.filename);
  const info = add(caption, "div");
  add(info, "strong", quote.filename);
  add(info, "span", `Versión ${quote.version} · ${placesText(quote.places)}`, "muted");
  if (quote.number) add(caption, "span", `[${quote.number}]`, "cite");
  highlight(figure, "blockquote", quote.text, query, "text");
}

// Borra lo que quedó en pantalla de otra empresa u otra persona.
function clearResults() {
  $("document-detail").close();
  ["document-list", "document-detail", "search-results", "ask-answer", "agent-list", "agent-result", "audit-list"]
    .forEach((id) => clear($(id)));
  ["search-query", "ask-question", "space-name", "agent-name", "agent-steps", "doc-filter"].forEach((id) => { $(id).value = ""; });
  $("agent-new").open = false;
  $("ask-examples").open = true;
  switchTab("documentos");
}

function showLogin() {
  state.token = "";
  state.me = null;
  localStorage.removeItem("korvia_token");
  clearResults();
  clear($("session"));
  $("app-panel").hidden = true;
  $("login-panel").hidden = false;
}

function setRole() {
  const membership = state.me.memberships.find((item) => item.tenant_id === state.tenantId);
  state.role = membership ? membership.role : "";
  const esMiembro = state.role === "member";
  $("role-label").textContent = esMiembro
    ? "Miembro · puede preguntar y ejecutar agentes"
    : "Puedes gestionar";
  $("space-form").hidden = esMiembro;
  $("upload-form").hidden = esMiembro;
  $("agent-new").hidden = esMiembro;
  document.querySelector('[data-tab="actividad"]').hidden = esMiembro;
}

async function loadMe() {
  state.me = await api("/api/auth/me");
  const session = $("session");
  clear(session);
  add(session, "span", state.me.user.email, "muted").title = state.me.user.email;
  button(session, "Salir", "ghost", logout);

  const tenants = $("tenant-select");
  clear(tenants);
  state.me.memberships.forEach((membership) => {
    add(tenants, "option", membership.tenant_name).value = membership.tenant_id;
  });
  state.tenantId = state.me.memberships[0].tenant_id;
  tenants.value = state.tenantId;
  setRole();
  $("login-panel").hidden = true;
  $("app-panel").hidden = false;
  await loadSpaces();
}

async function logout() {
  await api("/api/auth/logout", { method: "POST" });
  showLogin();
  notify("Sesión cerrada.");
}

async function loadSpaces(selectedId) {
  const spaces = await api(`${tenantPath()}/spaces`);
  const select = $("space-select");
  clear(select);
  spaces.forEach((space) => {
    add(select, "option", space.name).value = space.id;
  });
  state.spaceId = selectedId || (spaces.length ? spaces[0].id : "");
  select.value = state.spaceId;
  $("space-picker").hidden = !spaces.length;
  await loadDocuments();
  await loadAgents();
}

async function loadDocuments() {
  const list = $("document-list");
  $("dropzone").hidden = !state.spaceId;
  $("doc-tools").hidden = true;
  if (!state.spaceId) {
    clear(list);
    if (canWrite()) empty(list, "Empieza creando un área", "Por ejemplo “General” o “Mantenimiento”. Después podrás subir archivos.");
    else empty(list, "Todavía no hay áreas", "Pide al dueño o administrador que cree una.");
    return;
  }
  const data = await api(`${spacePath()}/documents`);
  clear(list);
  if (!data.documents.length) {
    empty(list, "Esta área está vacía", canWrite() ? "Sube tu primer archivo." : "Aún no han subido archivos.");
    return;
  }
  data.documents.forEach((entry) => {
    const row = add(list, "div", null, "card item");
    row.dataset.name = entry.filename.toLowerCase();
    fileBadge(row, entry.filename);
    const info = add(row, "div", null, "grow");
    add(info, "strong", entry.filename);
    add(info, "span", `Versión ${entry.version_count} · ${formatDate(entry.updated_at)}`, "muted");
    const extra = Object.entries(entry.metadata || {})
      .filter(([key]) => key !== "tipo_documento")
      .map(([key, value]) => `${key}: ${value}`)
      .join(" · ");
    if (extra) add(info, "span", extra, "muted");
    const actions = add(row, "div", null, "actions");
    button(actions, "Ver texto", "ghost", () => viewDocument(entry.id));
    if (canWrite()) button(actions, "Ocultar", "danger", () => hideDocument(entry));
  });
  $("doc-tools").hidden = false;
  filterDocuments();
}

function filterDocuments() {
  const text = $("doc-filter").value.trim().toLowerCase();
  const rows = [...$("document-list").querySelectorAll(".item")];
  rows.forEach((row) => { row.hidden = !row.dataset.name.includes(text); });
  const visible = rows.filter((row) => !row.hidden).length;
  $("doc-count").textContent = text
    ? `${visible} de ${plural(rows.length, "documento", "documentos")}`
    : plural(rows.length, "documento", "documentos");
}

async function hideDocument(entry) {
  const url = `${spacePath()}/documents/${entry.id}`;
  await api(url, { method: "DELETE" });
  await loadDocuments();
  notify(`Ocultaste ${entry.filename}.`, false, {
    label: "Deshacer",
    run: async () => {
      await api(`${url}/restore`, { method: "POST" });
      await loadDocuments();
    },
  });
}

async function viewDocument(documentId) {
  const data = await api(`${spacePath()}/documents/${documentId}`);
  const dialog = $("document-detail");
  clear(dialog);
  const head = add(dialog, "div", null, "dialog-head");
  add(head, "h3", `${data.filename} — versión ${data.version}`);
  button(head, "Cerrar", "ghost", async () => dialog.close());
  if (!data.chunks.length) add(dialog, "p", "Este documento no tiene texto extraído.", "fragment muted");
  data.chunks.forEach((chunk) => {
    const block = add(dialog, "div", null, "fragment");
    add(block, "p", chunk.text, "text");
    add(block, "small", (chunk.sources || []).join(" · "));
  });
  dialog.showModal();
}

async function uploadFiles(files) {
  const zone = $("dropzone");
  if (!files.length || !state.spaceId || zone.classList.contains("busy")) return;
  const url = `${spacePath()}/documents`;
  const title = $("dropzone-title");
  const original = title.textContent;
  const saved = [];
  const failed = [];
  zone.classList.add("busy");
  for (const [index, file] of files.entries()) {
    title.textContent = `Procesando ${index + 1} de ${files.length}: ${file.name}`;
    const body = new FormData();
    body.append("file", file);
    try {
      const result = await api(url, { method: "POST", body });
      saved.push(`${result.filename} (versión ${result.version})`);
    } catch (error) {
      failed.push(`${file.name}: ${error.message}`);
    }
  }
  zone.classList.remove("busy");
  title.textContent = original;
  $("upload-file").value = "";
  if (failed.length) notify(failed.join(" · "), true);
  else notify(saved.length === 1 ? `Guardado: ${saved[0]}.` : `Guardados ${saved.length} archivos.`);
  if (state.token) await run(loadDocuments);
}

/** Respuesta con sus fuentes; la usan las preguntas y los informes de agentes. */
function renderAnswer(parent, title, data) {
  const card = add(parent, "article", null, "card answer-card");
  add(card, "h3", title);
  if (data.insufficient_evidence) {
    add(card, "p", data.answer, "notice");
    return card;
  }
  // Sin modelo de IA la respuesta son fragmentos "[n] texto + Fuente": se muestran como citas.
  const found = [...data.answer.matchAll(/\[(\d+)\] ([\s\S]*?)\n {4}Fuente: [^\n]*/g)];
  if (found.length === data.sources.length) {
    found.forEach((match, index) => {
      const source = data.sources[index];
      renderQuote(card, {
        number: source.number,
        filename: source.filename,
        version: source.version,
        places: source.locations || [],
        text: match[2],
      }, title);
    });
    return card;
  }
  add(card, "p", data.answer, "text");
  const sources = add(card, "div", null, "sources");
  data.sources.forEach((source) => {
    add(sources, "span", `[${source.number}] ${source.filename} · v${source.version} · ${placesText(source.locations || [])}`, "chip");
  });
  return card;
}

async function askQuestion() {
  const question = $("ask-question").value.trim();
  if (!question) return;
  const data = await api(`${tenantPath()}/ask`, {
    method: "POST",
    body: JSON.stringify({ question, top_k: 5 }),
  });
  // La respuesta nueva va arriba y las anteriores quedan como historial de la sesión.
  const box = $("ask-answer");
  box.prepend(renderAnswer(box, question, data));
  $("ask-examples").open = false; // Deja la respuesta a la vista.
  $("ask-question").select();
}

async function searchDocuments() {
  const query = $("search-query").value.trim();
  if (!query) return;
  const data = await api(`${tenantPath()}/search`, {
    method: "POST",
    body: JSON.stringify({ query, top_k: 5 }),
  });
  const list = $("search-results");
  clear(list);
  if (!data.results.length) {
    empty(list, "Sin resultados", "Prueba con otras palabras.");
    return;
  }
  data.results.forEach((result) => {
    renderQuote(list, {
      filename: result.document_filename,
      version: result.version,
      places: result.sources || [],
      text: result.text,
    }, query);
  });
}

async function runAgent(agent) {
  const result = await api(`${tenantPath()}/agents/${agent.id}/run`, { method: "POST", body: "{}" });
  const box = $("agent-result");
  clear(box);
  const head = add(box, "div", null, "result-head");
  add(head, "h3", `Informe: ${agent.name}`);
  button(head, "Copiar informe", "ghost", async () => {
    await navigator.clipboard.writeText(result.report);
    notify("Informe copiado.");
  });
  result.steps.forEach((step) => renderAnswer(box, step.question, step));
  box.scrollIntoView({ behavior: "smooth" });
}

async function showHistory(agent) {
  const runs = await api(`${tenantPath()}/agents/${agent.id}/runs`);
  const box = $("agent-result");
  clear(box);
  add(box, "h3", `Historial: ${agent.name}`);
  if (!runs.length) empty(box, "Sin ejecuciones", "Este agente todavía no se ha ejecutado.");
  runs.forEach((entry) => {
    const row = add(box, "div", null, "card item");
    const info = add(row, "div", null, "grow");
    add(info, "strong", formatDate(entry.started_at));
    add(info, "span", entry.error || plural(entry.steps_count, "pregunta", "preguntas"), "muted");
    add(row, "span", entry.status === "ok" ? "Completado" : "Con error", entry.status === "ok" ? "badge" : "badge warn");
  });
  box.scrollIntoView({ behavior: "smooth" });
}

async function loadAgents() {
  const agents = await api(`${tenantPath()}/agents`);
  const list = $("agent-list");
  clear(list);
  if (!agents.length) {
    empty(list, "Todavía no hay agentes", canWrite() ? "Crea uno para repetir tus preguntas de siempre." : "Cuando creen uno podrás ejecutarlo.");
    return;
  }
  agents.forEach((agent) => {
    const row = add(list, "div", null, "card item");
    const info = add(row, "div", null, "grow");
    add(info, "strong", agent.name);
    add(info, "span", plural(agent.steps.length, "pregunta", "preguntas"), "muted");
    const actions = add(row, "div", null, "actions");
    button(actions, "Ejecutar", "", () => runAgent(agent));
    button(actions, "Historial", "ghost", () => showHistory(agent));
  });
}

async function loadAudit() {
  const events = await api(`${tenantPath()}/audit?limit=50`);
  const list = $("audit-list");
  clear(list);
  if (!events.length) {
    empty(list, "Sin actividad", "Aquí aparecerá lo que se haga en la empresa.");
    return;
  }
  events.forEach((event) => {
    const row = add(list, "div", null, "event");
    const info = add(row, "div");
    add(info, "strong", ACTIONS[event.action] || event.action);
    add(info, "div", [event.actor_email, event.summary].filter(Boolean).join(" · "), "muted");
    add(row, "time", formatDate(event.created_at), "muted");
  });
}

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((section) => {
    section.hidden = section.id !== `tab-${name}`;
  });
  document.querySelectorAll("#tabs button").forEach((item) => {
    const active = item.dataset.tab === name;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
}

async function enter(path, payload, passwordId, message) {
  const data = await api(path, { method: "POST", body: JSON.stringify(payload) });
  state.token = data.token;
  localStorage.setItem("korvia_token", data.token);
  $(passwordId).value = "";
  notify(message);
  await loadMe();
}

onSubmit("login-form", () => enter(
  "/api/auth/login",
  { email: $("login-email").value, password: $("login-password").value },
  "login-password",
  "Bienvenido.",
));

onSubmit("register-form", () => enter(
  "/api/auth/register",
  {
    email: $("register-email").value,
    password: $("register-password").value,
    company_name: $("register-company").value,
  },
  "register-password",
  "Cuenta creada.",
));

document.querySelectorAll("[data-auth]").forEach((item) => {
  item.addEventListener("click", () => {
    document.querySelectorAll("[data-auth]").forEach((other) => {
      other.classList.toggle("active", other === item);
      other.setAttribute("aria-pressed", String(other === item));
    });
    $("login-form").hidden = item.dataset.auth !== "login";
    $("register-form").hidden = item.dataset.auth !== "register";
  });
});

$("tenant-select").addEventListener("change", () => run(async () => {
  state.tenantId = $("tenant-select").value;
  clearResults();
  setRole();
  await loadSpaces();
}));

$("space-select").addEventListener("change", () => run(async () => {
  state.spaceId = $("space-select").value;
  await loadDocuments();
}));

onSubmit("space-form", async () => {
  const name = $("space-name").value.trim();
  if (!name) return;
  const space = await api(`${tenantPath()}/spaces`, { method: "POST", body: JSON.stringify({ name }) });
  $("space-name").value = "";
  notify("Área creada.");
  await loadSpaces(space.id);
});

$("upload-form").addEventListener("submit", (event) => event.preventDefault());
$("upload-file").addEventListener("change", () => uploadFiles([...$("upload-file").files]));

const dropzone = $("dropzone");
["dragenter", "dragover"].forEach((type) => dropzone.addEventListener(type, (event) => {
  event.preventDefault();
  dropzone.classList.add("over");
}));
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("over"));
dropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropzone.classList.remove("over");
  uploadFiles([...event.dataTransfer.files]);
});
// Soltar un archivo fuera de la zona no debe abrirlo y sacar a la persona de la página.
["dragover", "drop"].forEach((type) => window.addEventListener(type, (event) => event.preventDefault()));

$("doc-filter").addEventListener("input", filterDocuments);
document.querySelectorAll("[data-example]").forEach((item) => {
  item.addEventListener("click", () => {
    $("ask-question").value = item.dataset.example;
    $("ask-form").requestSubmit();
  });
});

onSubmit("search-form", searchDocuments);
onSubmit("ask-form", askQuestion);

onSubmit("agent-form", async () => {
  const steps = $("agent-steps").value.split("\n").map((line) => line.trim()).filter(Boolean);
  if (!steps.length) {
    notify("Escribe al menos una pregunta.", true);
    return;
  }
  await api(`${tenantPath()}/agents`, {
    method: "POST",
    body: JSON.stringify({ name: $("agent-name").value.trim(), steps }),
  });
  $("agent-name").value = "";
  $("agent-steps").value = "";
  $("agent-new").open = false;
  notify("Agente creado.");
  await loadAgents();
});

document.querySelectorAll("#tabs button").forEach((item) => {
  item.addEventListener("click", () => {
    switchTab(item.dataset.tab);
    if (item.dataset.tab === "actividad") run(loadAudit);
  });
});

if (state.token) {
  $("login-panel").hidden = true;
  loadMe().catch((error) => {
    notify(error.message, true);
    showLogin();
  });
}
