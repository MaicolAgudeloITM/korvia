const $ = (id) => document.getElementById(id);
const state = {
  token: localStorage.getItem("korvia_token") || "",
  me: null,
  tenantId: "",
  spaceId: "",
  role: "",
  tab: "preguntas",
};

const ACTIONS = {
  registro: "Creó la dependencia",
  inicio_sesion: "Entró",
  cierre_sesion: "Salió",
  crear_empresa: "Creó una dependencia",
  renombrar_empresa: "Cambió el nombre de la dependencia",
  invitar_miembro: "Agregó a una persona",
  cambiar_rol: "Cambió un rol",
  quitar_miembro: "Quitó un acceso",
  restablecer_contrasena: "Dio una contraseña temporal",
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

function notify(text, error = false) {
  const box = $("mensaje");
  box.textContent = text || "";
  box.classList.toggle("error", Boolean(error));
  if (text) {
    window.setTimeout(() => {
      if (box.textContent === text) box.textContent = "";
    }, 6000);
  }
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

const SVG_NS = "http://www.w3.org/2000/svg";

function icon(parent, name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.appendChild(use);
  parent.appendChild(svg);
}

function addButton(parent, text, className, action) {
  const button = add(parent, "button", text, `btn ${className || ""}`);
  button.type = "button";
  button.onclick = () => busy(button, () => action(button));
  return button;
}

// Evita dobles clics mientras el servidor responde.
async function busy(button, action) {
  if (button) button.disabled = true;
  await run(action);
  if (button) button.disabled = false;
}

function emptyState(parent, title, text) {
  const box = add(parent, "div", null, "empty");
  add(box, "strong", title);
  if (text) add(box, "p", text);
}

function loading(box, text) {
  clear(box);
  add(box, "p", text, "loading");
}

const formatDate = (value) =>
  new Date(value).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" });

const PLURALS = { "línea": "líneas", "página": "páginas", "fila": "filas", "diapositiva": "diapositivas" };

// ["línea 1", "línea 2", "línea 3"] se muestra como "líneas 1–3".
function compactLocations(locations = []) {
  const groups = [];
  locations.forEach((location) => {
    const match = /^(.*?)\s*(\d+)$/.exec(location);
    const last = groups[groups.length - 1];
    if (match && last && last.label === match[1] && Number(match[2]) === last.to + 1) {
      last.to += 1;
    } else if (match) {
      groups.push({ label: match[1], from: Number(match[2]), to: Number(match[2]) });
    } else {
      groups.push({ label: location });
    }
  });
  return groups.map((group) => {
    if (group.from === undefined) return group.label;
    if (group.from === group.to) return `${group.label} ${group.from}`;
    const word = group.label.split(" ").pop();
    const label = PLURALS[word] ? group.label.slice(0, -word.length) + PLURALS[word] : group.label;
    return `${label} ${group.from}–${group.to}`;
  }).join(", ");
}

function fileBadge(parent, filename) {
  const extension = filename.includes(".") ? filename.split(".").pop().toLowerCase() : "doc";
  const kinds = { pdf: "pdf", xlsx: "sheet", ods: "sheet", csv: "sheet", tsv: "sheet", pptx: "slides", odp: "slides" };
  add(parent, "span", extension.slice(0, 4), `filetype ${kinds[extension] || ""}`);
}

// Tarjeta de una cita: de dónde sale y el texto tal cual.
function citation(parent, { filename, detail, text, number }) {
  const card = add(parent, "article", null, "cite");
  const head = add(card, "header", null, "cite-head");
  fileBadge(head, filename);
  const title = add(head, "div");
  add(title, "strong", filename);
  add(title, "span", detail, "hint");
  if (number) add(head, "span", `Cita ${number}`, "cite-number");
  add(card, "blockquote", text, "literal");
}

function sourceCards(parent, sources) {
  sources.forEach((source) => citation(parent, {
    filename: source.filename,
    detail: `Versión ${source.version} · ${compactLocations(source.locations)}`,
    text: source.text,
    number: source.number,
  }));
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (response.status === 401 && state.token && path !== "/api/auth/logout") {
    endSession();
    throw new Error("Tu sesión venció. Vuelve a entrar.");
  }
  if (!response.ok) {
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

const tenantPath = () => `/api/tenants/${encodeURIComponent(state.tenantId)}`;
const spacePath = () => `${tenantPath()}/spaces/${encodeURIComponent(state.spaceId)}`;
const canWrite = () => ["owner", "admin", "editor"].includes(state.role);
const canManage = () => state.role === "owner" || state.role === "admin";

// De mayor a menor alcance.
const ROLES = {
  owner: { name: "Superusuario", rank: 3, can: "Todo, incluso nombrar administradores y otros superusuarios." },
  admin: { name: "Administrador", rank: 2, can: "Gestiona editores y miembros, documentos y agentes." },
  editor: { name: "Editor", rank: 1, can: "Sube documentos, crea áreas y agentes." },
  member: { name: "Miembro", rank: 0, can: "Pregunta, busca y ejecuta agentes." },
};
const assignableRoles = () => Object.keys(ROLES)
  .filter((role) => state.role === "owner" || ROLES[role].rank < ROLES[state.role].rank);

function setRole() {
  const membership = state.me.memberships.find((item) => item.tenant_id === state.tenantId);
  state.role = membership ? membership.role : "";
  const esMiembro = state.role === "member";
  $("role-label").textContent = esMiembro
    ? "Miembro · puede preguntar y ejecutar agentes"
    : ROLES[state.role].name;
  $("user-role").textContent = ROLES[state.role].name;
  $("space-form").hidden = esMiembro;
  $("upload-form").hidden = esMiembro;
  const allowed = { usuarios: canManage(), actividad: state.role === "owner" };
  Object.entries(allowed).forEach(([tab, can]) => {
    document.querySelector(`[data-tab="${tab}"]`).hidden = !can;
    if (!can && state.tab === tab) switchTab("preguntas");
  });
  $("manage-users").hidden = !canManage();
  renderWorkspaces();
}

function showApp() {
  $("login-panel").hidden = true;
  $("password-panel").hidden = true;
  $("app-panel").hidden = false;
}

async function loadMe() {
  state.me = await api("/api/auth/me");
  showUser();

  if (state.me.user.must_change_password) {
    askPassword(true);
    return;
  }
  if (!state.me.memberships.length) {
    await logout();
    notify("Tu cuenta ya no tiene acceso a ninguna dependencia.", true);
    return;
  }

  const known = state.me.memberships.some((item) => item.tenant_id === state.tenantId);
  if (!known) state.tenantId = state.me.memberships[0].tenant_id;
  resetResults();
  switchTab("preguntas");
  setRole();
  showApp();
  await loadSpaces();
  startGuide(false);
}

// "Ana Pérez" da "AP"; sin nombre se usan las dos primeras letras del correo.
function initials(name, email) {
  const words = (name || "").split(" ").filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : (words[0] || email).slice(0, 2);
  return letters.toUpperCase();
}

function showUser() {
  const { email, full_name: fullName } = state.me.user;
  $("user-email").textContent = email;
  $("user-name").textContent = fullName || email.split("@")[0];
  $("user-avatar").textContent = initials(fullName, email);
}

const MENUS = [["user-button", "user-menu", "session"], ["workspace-button", "workspace-menu", "workspace"]];

// Abre el menú indicado y cierra el resto; sin nombre los cierra todos.
function toggleMenu(open) {
  MENUS.forEach(([button, menu]) => {
    $(menu).hidden = menu !== open;
    $(button).setAttribute("aria-expanded", String(menu === open));
  });
}

function renderWorkspaces() {
  const list = $("workspace-list");
  clear(list);
  state.me.memberships.forEach((membership) => {
    const current = membership.tenant_id === state.tenantId;
    const letter = membership.tenant_name.slice(0, 1).toUpperCase();
    if (current) {
      $("workspace-initial").textContent = letter;
      $("workspace-name").textContent = membership.tenant_name;
      $("workspace-role").textContent = ROLES[membership.role].name;
      $("workspace-button").title = membership.tenant_name;
    }
    const item = add(list, "button", null, "workspace-item");
    item.type = "button";
    if (current) item.setAttribute("aria-current", "true");
    add(item, "span", letter, "avatar square");
    const text = add(item, "span", null, "user-text");
    add(text, "strong", membership.tenant_name);
    add(text, "span", ROLES[membership.role].name);
    if (current) icon(item, "check");
    item.onclick = () => {
      toggleMenu();
      if (!current) run(() => switchTenant(membership.tenant_id));
    };
  });
}

async function switchTenant(tenantId) {
  state.tenantId = tenantId;
  resetResults();
  setRole();
  await loadSpaces();
  if (state.tab === "actividad") await loadAudit();
  if (state.tab === "usuarios") await loadUsers();
}

function showAccount() {
  switchTab("cuenta");
  $("profile-name").value = state.me.user.full_name;
  $("profile-email").value = state.me.user.email;
  const list = $("profile-memberships");
  clear(list);
  state.me.memberships.forEach((membership) => {
    const item = add(list, "li");
    add(item, "strong", membership.tenant_name);
    add(item, "span", ROLES[membership.role].name);
  });
}

const systemDark = window.matchMedia("(prefers-color-scheme: dark)");

// Si la persona no ha elegido, se usa el del equipo.
const savedTheme = () => localStorage.getItem("korvia_tema") || (systemDark.matches ? "dark" : "light");

function applyTheme(theme) {
  const dark = theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.querySelectorAll("[data-theme-option]").forEach((button) => {
    button.setAttribute("aria-pressed", String((button.dataset.themeOption === "dark") === dark));
  });
}

function chooseTheme(theme) {
  localStorage.setItem("korvia_tema", theme);
  applyTheme(theme);
}

function setRail(rail) {
  $("app-panel").classList.toggle("rail", rail);
}

// En tableta el menú va contraído; en computador, como lo dejó la persona.
const tablet = window.matchMedia("(min-width: 621px) and (max-width: 900px)");
const wantsRail = () => tablet.matches || localStorage.getItem("korvia_menu") === "contraido";

function startGuide(replay) {
  switchTab("preguntas");
  const options = { userId: state.me.user.id, canWrite: canWrite() };
  // Solo el superusuario pone o cambia el nombre de la dependencia.
  if (state.role === "owner") {
    const tenantId = state.tenantId;
    const current = state.me.memberships.find((item) => item.tenant_id === tenantId).tenant_name;
    options.tenantName = current === "Mi dependencia" ? "" : current;
    options.saveTenantName = (name) => renameTenant(tenantId, name);
  }
  if (replay) Tour.start(options);
  else Tour.startIfNew(options);
}

async function renameTenant(tenantId, name) {
  const saved = await api(`/api/tenants/${encodeURIComponent(tenantId)}`, {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
  state.me.memberships.find((item) => item.tenant_id === tenantId).tenant_name = saved.name;
  renderWorkspaces();
}

function showAccess(view) {
  $("login-view").hidden = view !== "login";
  $("register-view").hidden = view !== "register";
  $(view === "login" ? "login-email" : "register-name").focus();
}

function askPassword(forced) {
  Tour.stop();
  $("password-form").reset();
  $("password-hint").textContent = forced
    ? "Entraste con una contraseña temporal. Crea la tuya para continuar."
    : "Se cerrarán tus otras sesiones.";
  $("password-cancel").textContent = forced ? "Salir" : "Cancelar";
  $("password-cancel").onclick = () => (forced ? run(logout) : showApp());
  $("login-panel").hidden = true;
  $("app-panel").hidden = true;
  $("password-panel").hidden = false;
}

async function logout() {
  await api("/api/auth/logout", { method: "POST" });
  endSession();
  notify("Sesión cerrada.");
}

function endSession() {
  state.token = "";
  state.me = null;
  localStorage.removeItem("korvia_token");
  Tour.stop();
  toggleMenu();
  $("app-panel").hidden = true;
  $("password-panel").hidden = true;
  $("login-panel").hidden = false;
  showAccess("login");
}

async function loadSpaces() {
  const spaces = await api(`${tenantPath()}/spaces`);
  const select = $("space-select");
  clear(select);
  spaces.forEach((space) => {
    const option = document.createElement("option");
    option.value = space.id;
    option.textContent = space.name;
    select.appendChild(option);
  });
  state.spaceId = spaces.length ? spaces[0].id : "";
  select.value = state.spaceId;
  await loadDocuments();
  await loadAgents();
}

async function loadDocuments() {
  const list = $("document-list");
  clear(list);
  $("document-count").textContent = "Documentos";
  $("document-filter").value = "";
  if (!state.spaceId) {
    emptyState(list, "Todavía no hay áreas", "Crea un área para poder subir documentos.");
    return;
  }
  const data = await api(`${spacePath()}/documents`);
  const total = data.documents.length;
  $("document-count").textContent = total === 1 ? "1 documento" : `${total} documentos`;
  if (!total) {
    emptyState(list, "Esta área está vacía", "Los documentos que subas aparecerán aquí.");
    return;
  }
  data.documents.forEach((entry) => documentRow(list, entry));
}

function documentRow(list, entry) {
  const item = add(list, "div", null, "doc");
  item.dataset.name = entry.filename.toLowerCase();
  const row = add(item, "div", null, "doc-row");
  fileBadge(row, entry.filename);
  const name = add(row, "div", null, "doc-name");
  add(name, "strong", entry.filename);
  const metadata = Object.entries(entry.metadata || {})
    .filter(([key]) => key !== "tipo_documento") // ya se ve en la etiqueta
    .map(([key, value]) => `${key}: ${value}`);
  add(name, "span", [`Versión ${entry.version_count}`, ...metadata].join(" · "), "hint");
  const actions = add(row, "div", null, "doc-actions");

  const view = add(actions, "button", null, "btn quiet");
  view.type = "button";
  view.setAttribute("aria-expanded", "false");
  const viewLabel = add(view, "span", "Ver texto");
  icon(view, "chevron");
  view.onclick = () => busy(view, () => toggleDocument(item, view, viewLabel, entry.id));

  if (canWrite()) {
    let armed = false;
    const hide = addButton(actions, "Ocultar", "quiet danger", async () => {
      if (!armed) {
        // Pide un segundo clic para no ocultar por accidente.
        armed = true;
        hide.textContent = "¿Seguro? Ocultar";
        window.setTimeout(() => {
          armed = false;
          hide.textContent = "Ocultar";
        }, 4000);
        return;
      }
      await api(`${spacePath()}/documents/${entry.id}`, { method: "DELETE" });
      notify("Documento ocultado.");
      await loadDocuments();
    });
  }
}

// El texto se abre justo debajo del documento elegido.
async function toggleDocument(item, button, label, documentId) {
  const open = item.querySelector(".doc-text");
  if (open) {
    open.remove();
    item.classList.remove("open");
    button.setAttribute("aria-expanded", "false");
    label.textContent = "Ver texto";
    return;
  }
  const data = await api(`${spacePath()}/documents/${documentId}`);
  const panel = add(item, "div", null, "doc-text");
  item.classList.add("open");
  button.setAttribute("aria-expanded", "true");
  label.textContent = "Ocultar texto";
  if (!data.chunks.length) add(panel, "p", "Este documento no tiene texto extraído.", "loading");
  data.chunks.forEach((chunk) => {
    const block = add(panel, "div", null, "fragment");
    add(block, "span", compactLocations(chunk.sources), "hint");
    add(block, "p", chunk.text, "literal");
  });
  item.scrollIntoView({ block: "nearest" });
}

async function searchDocuments(query) {
  const list = $("search-results");
  loading(list, "Buscando…");
  const data = await api(`${tenantPath()}/search`, {
    method: "POST",
    body: JSON.stringify({ query, top_k: 5 }),
  });
  clear(list);
  if (!data.results.length) {
    emptyState(list, "No encontré fragmentos parecidos", "Prueba con palabras que aparezcan en el documento.");
    return;
  }
  data.results.forEach((result) => citation(list, {
    filename: result.document_filename,
    detail: compactLocations(result.sources),
    text: result.text,
  }));
}

async function askQuestion(question) {
  const box = $("ask-answer");
  loading(box, "Revisando los documentos…");
  const answer = await api(`${tenantPath()}/ask`, {
    method: "POST",
    body: JSON.stringify({ question, top_k: 5 }),
  });
  clear(box);
  if (!answer.sources.length) {
    emptyState(box, "No está en los documentos", answer.answer);
    return;
  }
  // Sin modelo de IA la respuesta son las mismas citas: basta con las tarjetas.
  if (answer.provider === "extractive") {
    add(box, "p", "Texto tal como aparece en los documentos. Confirma que responda tu pregunta.", "hint");
  } else {
    add(box, "p", answer.answer, "literal");
  }
  sourceCards(box, answer.sources);
}

async function loadAgents() {
  const list = $("agent-list");
  clear(list);
  const agents = await api(`${tenantPath()}/agents`);
  if (!agents.length) emptyState(list, "Todavía no hay agentes");
  agents.forEach((agent) => {
    const card = add(list, "div", null, "panel");
    add(card, "h3", agent.name);
    add(card, "span", agent.steps.length === 1 ? "1 pregunta" : `${agent.steps.length} preguntas`, "hint");
    const actions = add(card, "div", null, "agent-actions");
    addButton(actions, "Ejecutar", "primary", () => runAgent(agent));
    addButton(actions, "Historial", "quiet", () => showHistory(agent));
  });
}

async function runAgent(agent) {
  const box = $("agent-result");
  loading(box, "Preparando el informe…");
  const result = await api(`${tenantPath()}/agents/${agent.id}/run`, { method: "POST", body: "{}" });
  clear(box);
  add(box, "h3", `Informe: ${agent.name}`);
  // Si el agente falló, no hay pasos: se muestra el motivo.
  if (result.status !== "ok") add(box, "p", result.report, "literal");
  result.steps.forEach((step, index) => {
    const section = add(box, "div", null, "step");
    add(section, "h4", `${index + 1}. ${step.question}`);
    if (!step.sources.length) add(section, "p", step.answer, "hint");
    else if (!step.answer.startsWith("Texto exacto")) add(section, "p", step.answer, "literal");
    sourceCards(section, step.sources);
  });
}

async function showHistory(agent) {
  const runs = await api(`${tenantPath()}/agents/${agent.id}/runs`);
  const box = $("agent-result");
  clear(box);
  add(box, "h3", `Historial: ${agent.name}`);
  if (!runs.length) {
    emptyState(box, "Todavía no se ha ejecutado");
    return;
  }
  const timeline = add(box, "div", null, "timeline");
  runs.forEach((entry) => {
    const line = add(timeline, "div", null, "event");
    add(line, "time", formatDate(entry.started_at));
    add(line, "span", `${entry.status === "ok" ? "Completado" : "Falló"} · ${entry.steps_count} preguntas`);
  });
}

async function loadUsers() {
  const select = $("member-role");
  clear(select);
  assignableRoles().forEach((role) => {
    add(select, "option", ROLES[role].name).value = role;
  });
  select.value = "member";

  const guide = $("role-guide");
  clear(guide);
  Object.values(ROLES).forEach((role) => {
    const item = add(guide, "div");
    add(item, "dt", role.name);
    add(item, "dd", role.can);
  });

  const list = $("member-list");
  const { members } = await api(`${tenantPath()}/members`);
  clear(list);
  members.forEach((member) => memberRow(list, member));
}

function memberRow(list, member) {
  const url = `${tenantPath()}/members/${member.user_id}`;
  const isMe = member.user_id === state.me.user.id;
  const editable = !isMe && assignableRoles().includes(member.role);
  const row = add(add(list, "div", null, "doc"), "div", null, "doc-row");
  add(row, "span", initials(member.full_name, member.email), "avatar");
  const name = add(row, "div", null, "doc-name");
  add(name, "strong", member.full_name || member.email);
  const detail = [member.full_name ? member.email : "", ROLES[member.role].name, isMe ? "tú" : ""];
  add(name, "span", detail.filter(Boolean).join(" · "), "hint");
  if (!editable) return;

  const actions = add(row, "div", null, "doc-actions");
  const select = add(actions, "select");
  select.setAttribute("aria-label", `Rol de ${member.email}`);
  assignableRoles().forEach((role) => {
    add(select, "option", ROLES[role].name).value = role;
  });
  select.value = member.role;
  select.onchange = () => run(async () => {
    try {
      await api(url, { method: "PATCH", body: JSON.stringify({ role: select.value }) });
      notify("Rol actualizado.");
    } finally {
      await loadUsers();
    }
  });
  confirmButton(actions, "Nueva contraseña", "quiet", async () => {
    const data = await api(`${url}/password`, { method: "POST" });
    showSecret(member.email, data.temporary_password);
  });
  confirmButton(actions, "Quitar", "quiet danger", async () => {
    await api(url, { method: "DELETE" });
    notify("Acceso retirado.");
    await loadUsers();
  });
}

// Pide un segundo clic antes de una acción delicada.
function confirmButton(parent, text, className, action) {
  let armed = false;
  const button = addButton(parent, text, className, async () => {
    if (!armed) {
      armed = true;
      button.textContent = `¿Seguro? ${text}`;
      window.setTimeout(() => {
        armed = false;
        button.textContent = text;
      }, 4000);
      return;
    }
    await action();
  });
}

// La contraseña temporal se muestra una sola vez.
function showSecret(email, password) {
  const box = $("member-secret");
  clear(box);
  box.hidden = false;
  add(box, "strong", `Contraseña temporal de ${email}`);
  add(box, "code", password);
  add(box, "p", "Cópiala y entrégasela. No se volverá a mostrar y deberá cambiarla al entrar.", "hint");
  const actions = add(box, "div", null, "agent-actions");
  addButton(actions, "Copiar", "", async () => {
    await navigator.clipboard.writeText(password);
    notify("Copiada.");
  });
  addButton(actions, "Cerrar", "quiet", () => {
    clear(box);
    box.hidden = true;
  });
}

async function loadAudit() {
  const list = $("audit-list");
  clear(list);
  const events = await api(`${tenantPath()}/audit?limit=50`);
  if (!events.length) emptyState(list, "Todavía no hay actividad registrada");
  events.forEach((event) => {
    const row = add(list, "div", null, "event");
    add(row, "time", formatDate(event.created_at));
    const body = add(row, "div");
    add(body, "strong", ACTIONS[event.action] || event.action);
    add(body, "span", event.summary || "");
    add(body, "span", event.actor_email || "", "hint");
  });
}

const PAGES = {
  preguntas: ["Preguntar", "Respuestas con el texto de los documentos y su ubicación."],
  documentos: ["Documentos", "Lo que KORVIA puede consultar, organizado por áreas."],
  buscar: ["Buscar", "Encuentra los fragmentos donde aparece un tema."],
  agentes: ["Agentes", "Grupos de preguntas que se responden en un solo informe."],
  usuarios: ["Usuarios", "Quién tiene acceso y qué puede hacer."],
  actividad: ["Actividad", "Quién hizo qué y cuándo."],
  cuenta: ["Mi cuenta", "Tus datos y tu seguridad."],
};

// Al cambiar de cuenta o dependencia no deben quedar respuestas anteriores.
const initialResults = ["ask-answer", "search-results", "agent-result"].map((id) => [id, $(id).cloneNode(true)]);

function resetResults() {
  clear($("member-secret"));
  $("member-secret").hidden = true;
  initialResults.forEach(([id, original]) => {
    $(id).replaceChildren(...original.cloneNode(true).childNodes);
  });
}

function switchTab(name) {
  state.tab = name;
  document.querySelector(".workspace").dataset.tab = name;
  document.querySelectorAll(".tab").forEach((section) => {
    section.hidden = section.id !== `tab-${name}`;
  });
  document.querySelectorAll("#tabs button").forEach((button) => {
    if (button.dataset.tab === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const [title, subtitle] = PAGES[name];
  $("page-title").textContent = title;
  $("page-subtitle").textContent = subtitle;
}

$("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: $("login-email").value, password: $("login-password").value }),
    });
    state.token = data.token;
    localStorage.setItem("korvia_token", data.token);
    $("login-password").value = "";
    notify("Bienvenido.");
    await loadMe();
  });
});

$("register-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("register-password").value !== $("register-repeat").value) {
    notify("Las contraseñas no coinciden.", true);
    return;
  }
  busy(event.submitter, async () => {
    const data = await api("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        email: $("register-email").value,
        password: $("register-password").value,
        full_name: $("register-name").value,
      }),
    });
    state.token = data.token;
    localStorage.setItem("korvia_token", data.token);
    $("register-form").reset();
    showAccess("login");
    notify("Cuenta creada.");
    await loadMe();
  });
});

$("show-register").addEventListener("click", () => showAccess("register"));
$("show-login").addEventListener("click", () => showAccess("login"));

$("member-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const email = $("member-email").value.trim();
    const created = await api(`${tenantPath()}/members`, {
      method: "POST",
      body: JSON.stringify({ email, role: $("member-role").value }),
    });
    $("member-email").value = "";
    if (created.temporary_password) showSecret(created.email, created.temporary_password);
    else notify("Ya tenía cuenta: ahora tiene acceso.");
    await loadUsers();
  });
});

$("password-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("password-new").value !== $("password-repeat").value) {
    notify("Las contraseñas nuevas no coinciden.", true);
    return;
  }
  busy(event.submitter, async () => {
    await api("/api/auth/password", {
      method: "POST",
      body: JSON.stringify({
        current_password: $("password-current").value,
        new_password: $("password-new").value,
      }),
    });
    $("password-form").reset();
    notify("Contraseña actualizada.");
    await loadMe();
  });
});

$("profile-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    state.me.user = await api("/api/auth/profile", {
      method: "PATCH",
      body: JSON.stringify({ full_name: $("profile-name").value }),
    });
    showUser();
    $("profile-name").value = state.me.user.full_name;
    notify("Datos guardados.");
  });
});

$("space-select").addEventListener("change", () => run(async () => {
  state.spaceId = $("space-select").value;
  await loadDocuments();
}));

$("space-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const name = $("space-name").value.trim();
  if (!name) return;
  run(async () => {
    await api(`${tenantPath()}/spaces`, { method: "POST", body: JSON.stringify({ name }) });
    $("space-name").value = "";
    notify("Área creada.");
    await loadSpaces();
  });
});

$("upload-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const file = $("upload-file").files[0];
  if (!file) return;
  if (!state.spaceId) {
    notify("Elige un área antes de subir el archivo.", true);
    return;
  }
  const body = new FormData();
  body.append("file", file);
  busy(event.submitter, async () => {
    const saved = await api(`${spacePath()}/documents`, { method: "POST", body });
    notify(`Guardado: ${saved.filename} (versión ${saved.version}).`);
    $("upload-file").value = "";
    showChosenFile();
    await loadDocuments();
  });
});

$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, () => searchDocuments($("search-query").value.trim()));
});

$("ask-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, () => askQuestion($("ask-question").value.trim()));
});

$("agent-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const steps = $("agent-steps").value.split("\n").map((line) => line.trim()).filter(Boolean);
  if (!steps.length) {
    notify("Escribe al menos una pregunta.", true);
    return;
  }
  run(async () => {
    await api(`${tenantPath()}/agents`, {
      method: "POST",
      body: JSON.stringify({ name: $("agent-name").value.trim(), steps }),
    });
    $("agent-name").value = "";
    $("agent-steps").value = "";
    notify("Agente creado.");
    await loadAgents();
  });
});

MENUS.forEach(([button, menu]) => {
  $(button).addEventListener("click", () => toggleMenu($(menu).hidden ? menu : ""));
});
document.addEventListener("click", (event) => {
  if (!MENUS.some(([, , area]) => $(area).contains(event.target))) toggleMenu();
});
document.addEventListener("keydown", (event) => {
  const open = MENUS.find(([, menu]) => !$(menu).hidden);
  if (event.key === "Escape" && open) {
    toggleMenu();
    $(open[0]).focus();
  }
});
$("open-account").addEventListener("click", () => {
  toggleMenu();
  showAccount();
});
$("manage-users").addEventListener("click", () => {
  toggleMenu();
  switchTab("usuarios");
  run(loadUsers);
});
$("tour-replay").addEventListener("click", () => {
  toggleMenu();
  startGuide(true);
});
$("change-password").addEventListener("click", () => {
  askPassword(false);
});
$("sign-out").addEventListener("click", () => run(logout));
document.querySelectorAll("[data-theme-option]").forEach((button) => {
  button.addEventListener("click", () => chooseTheme(button.dataset.themeOption));
});
document.querySelector(".theme-switch").addEventListener("click", () => {
  chooseTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});
applyTheme(savedTheme());

$("collapse").addEventListener("click", () => {
  const rail = !$("app-panel").classList.contains("rail");
  localStorage.setItem("korvia_menu", rail ? "contraido" : "amplio");
  setRail(rail);
});
tablet.addEventListener("change", () => setRail(wantsRail()));
setRail(wantsRail());

document.querySelectorAll("#tabs button").forEach((button) => {
  button.addEventListener("click", () => {
    switchTab(button.dataset.tab);
    if (button.dataset.tab === "actividad") run(loadAudit);
    if (button.dataset.tab === "usuarios") run(loadUsers);
  });
});

const uploadPrompt = $("upload-name").textContent;

function showChosenFile() {
  const file = $("upload-file").files[0];
  $("upload-name").textContent = file ? file.name : uploadPrompt;
}

$("upload-file").addEventListener("change", showChosenFile);
["dragenter", "dragover"].forEach((type) => $("dropzone").addEventListener(type, (event) => {
  event.preventDefault();
  $("dropzone").classList.add("over");
}));
["dragleave", "drop"].forEach((type) => $("dropzone").addEventListener(type, (event) => {
  event.preventDefault();
  $("dropzone").classList.remove("over");
}));
$("dropzone").addEventListener("drop", (event) => {
  if (!event.dataTransfer.files.length) return;
  $("upload-file").files = event.dataTransfer.files;
  showChosenFile();
});

$("document-filter").addEventListener("input", () => {
  const wanted = $("document-filter").value.trim().toLowerCase();
  document.querySelectorAll("#document-list .doc").forEach((item) => {
    item.hidden = !item.dataset.name.includes(wanted);
  });
});

if (state.token) {
  loadMe().catch((error) => {
    notify(error.message, true);
    state.token = "";
    localStorage.removeItem("korvia_token");
    $("app-panel").hidden = true;
    $("login-panel").hidden = false;
  });
}
