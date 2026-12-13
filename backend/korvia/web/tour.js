// Guía rápida: ilumina una parte de la pantalla y atenúa lo demás.
const Tour = (() => {
  const STEPS = [
    { title: "Te damos la bienvenida a Korvia", text: "En menos de un minuto verás cómo usarlo." },
    {
      target: '[data-tab="documentos"]',
      title: "Documentos",
      text: "Aquí están los archivos que Korvia puede consultar.",
      writerText: "Empieza aquí: crea un área y sube tus archivos.",
    },
    { target: "#ask-form", title: "Pregunta", text: "Escribe tu duda. Verás el texto del documento, con su archivo y ubicación." },
    { target: '[data-tab="buscar"]', title: "Buscar", text: "Encuentra dónde aparece un tema." },
    { target: '[data-tab="agentes"]', title: "Agentes", text: "Responden varias preguntas en un solo informe." },
    { target: '[data-tab="usuarios"]', title: "Usuarios", text: "Agrega personas y elige qué puede hacer cada una." },
    { target: "#user-button", title: "Tu cuenta", text: "Aquí editas tus datos y tu contraseña, cambias entre día y noche y repites esta guía." },
  ];

  let steps = [];
  let index = 0;
  let layer = null;
  let parts = {};
  let storageKey = "";
  let writer = false;
  let tenant = {};

  const visible = (selector) => {
    const element = document.querySelector(selector);
    return element && element.getClientRects().length ? element : null;
  };

  function element(tag, className, parent, text) {
    const node = document.createElement(tag);
    node.className = className;
    if (text) node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  function build() {
    layer = element("div", "tour", document.body);
    parts.shades = [0, 1, 2, 3].map(() => element("div", "tour-shade", layer));
    parts.ring = element("div", "tour-ring", layer);
    parts.card = element("div", "tour-card", layer);
    parts.card.setAttribute("role", "dialog");
    parts.card.setAttribute("aria-modal", "true");
    parts.card.setAttribute("aria-labelledby", "tour-title");
    parts.count = element("p", "tour-count", parts.card);
    parts.title = element("h3", "tour-title", parts.card);
    parts.title.id = "tour-title";
    parts.text = element("p", "tour-text", parts.card);
    parts.field = element("label", "tour-field", parts.card, "Nombre de tu dependencia");
    parts.input = element("input", "", parts.field);
    parts.input.type = "text";
    parts.input.maxLength = 200;
    parts.input.placeholder = "Ejemplo: Sistemas";
    parts.input.value = tenant.name || "";
    parts.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") parts.next.click();
    });
    const actions = element("div", "tour-actions", parts.card);
    parts.skip = element("button", "btn quiet tour-skip", actions, "Saltar");
    parts.back = element("button", "btn", actions, "Atrás");
    parts.next = element("button", "btn primary", actions, "Siguiente");
    parts.skip.onclick = end;
    parts.back.onclick = () => show(index - 1);
    parts.next.onclick = advance;
  }

  // Si escribió el nombre de la dependencia, se guarda antes de seguir.
  async function advance() {
    const name = parts.input.value.trim();
    if (index === 0 && tenant.save && name && name !== tenant.name) {
      parts.next.disabled = true;
      try {
        await tenant.save(name);
        tenant.name = name;
      } catch (error) {
        parts.text.textContent = `No se pudo guardar: ${error.message}`;
        return;
      } finally {
        if (layer) parts.next.disabled = false;
      }
    }
    if (!layer) return;
    if (index === steps.length - 1) end();
    else show(index + 1);
  }

  const box = (node, left, top, width, height) => {
    Object.assign(node.style, {
      left: `${left}px`, top: `${top}px`, width: `${Math.max(0, width)}px`, height: `${Math.max(0, height)}px`,
    });
  };

  // Cuatro paneles rodean el elemento: así solo él queda nítido.
  function place() {
    if (!layer) return;
    const step = steps[index];
    const target = step.target && visible(step.target);
    const width = window.innerWidth;
    const height = window.innerHeight;
    const card = parts.card;
    parts.ring.hidden = !target;
    if (!target) {
      box(parts.shades[0], 0, 0, width, height);
      parts.shades.slice(1).forEach((shade) => box(shade, 0, 0, 0, 0));
      card.style.left = `${(width - card.offsetWidth) / 2}px`;
      card.style.top = `${(height - card.offsetHeight) / 2}px`;
      return;
    }
    const rect = target.getBoundingClientRect();
    const pad = 6;
    const left = Math.max(0, rect.left - pad);
    const top = Math.max(0, rect.top - pad);
    const right = Math.min(width, rect.right + pad);
    const bottom = Math.min(height, rect.bottom + pad);
    box(parts.shades[0], 0, 0, width, top);
    box(parts.shades[1], 0, bottom, width, height - bottom);
    box(parts.shades[2], 0, top, left, bottom - top);
    box(parts.shades[3], right, top, width - right, bottom - top);
    box(parts.ring, left, top, right - left, bottom - top);

    const gap = 14;
    const clamp = (value, max) => Math.min(Math.max(12, value), Math.max(12, max - 12));
    let x = clamp(left, width - card.offsetWidth);
    let y = bottom + gap;
    if (right + gap + card.offsetWidth < width && right - left < width / 3) {
      x = right + gap;
      y = clamp(top, height - card.offsetHeight);
    } else if (y + card.offsetHeight > height - 12) {
      y = clamp(top - gap - card.offsetHeight, height - card.offsetHeight);
    }
    card.style.left = `${x}px`;
    card.style.top = `${y}px`;
  }

  function show(next) {
    index = next;
    const step = steps[index];
    parts.count.textContent = `${index + 1} de ${steps.length}`;
    parts.title.textContent = step.title;
    parts.text.textContent = (writer && step.writerText) || step.text;
    parts.back.hidden = index === 0;
    parts.skip.hidden = index === steps.length - 1;
    parts.next.textContent = index === steps.length - 1 ? "Empezar" : "Siguiente";
    const target = step.target && visible(step.target);
    if (target) target.scrollIntoView({ block: "nearest" });
    parts.field.hidden = !(index === 0 && tenant.save);
    place();
    (parts.field.hidden ? parts.next : parts.input).focus({ preventScroll: true });
  }

  function onKey(event) {
    if (event.key === "Escape") end();
    // Dentro del campo, las flechas mueven el cursor.
    if (event.target === parts.input) return;
    if (event.key === "ArrowRight" && index < steps.length - 1) show(index + 1);
    if (event.key === "ArrowLeft" && index > 0) show(index - 1);
  }

  function start(options) {
    end(false);
    writer = Boolean(options.canWrite);
    storageKey = `korvia_guia_${options.userId}`;
    tenant = { name: options.tenantName, save: options.saveTenantName };
    window.scrollTo(0, 0);
    steps = STEPS.filter((step) => !step.target || visible(step.target));
    build();
    document.getElementById("app-panel").inert = true;
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("keydown", onKey);
    show(0);
  }

  function end(remember = true) {
    if (!layer) return;
    layer.remove();
    layer = null;
    parts = {};
    document.getElementById("app-panel").inert = false;
    window.removeEventListener("resize", place);
    window.removeEventListener("scroll", place, true);
    document.removeEventListener("keydown", onKey);
    if (remember !== false) localStorage.setItem(storageKey, "vista");
  }

  return {
    start,
    stop: () => end(false),
    startIfNew(options) {
      if (!localStorage.getItem(`korvia_guia_${options.userId}`)) start(options);
    },
  };
})();
