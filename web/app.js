const $ = (id) => document.getElementById(id);
const api = (path, opts) => fetch(`/api${path}`, opts).then(async (r) => {
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
});

let active = false;

async function refreshStatus() {
  try {
    const s = await api("/status");
    active = s.active;
    $("power").classList.toggle("on", s.active);
    $("power").classList.toggle("off", !s.active);
    $("status-label").textContent = s.active ? "Servidor ACTIVO" : "Servidor APAGADO";
    $("f-dnsmasq").textContent = s.active ? "activo" : "detenido";
    $("f-http").textContent = s.active ? `:${s.http_port} activo` : "detenido";
    $("f-tftp").textContent = s.active ? "activo (udp/69)" : "detenido";
    $("f-iface").textContent = s.interface ?? "—";
    $("f-ip").textContent = s.ip ?? "—";
    $("f-isodir").textContent = s.iso_dir;
    $("dz-isodir").textContent = s.iso_dir;
    $("wifi-warning").classList.toggle("hidden", !s.wireless);
  } catch (e) {
    $("status-label").textContent = "daemon no responde";
  }
}

$("power").addEventListener("click", async () => {
  $("power").disabled = true;
  try {
    await api("/power", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: active ? "stop" : "start" }),
    });
  } catch (e) {
    log(`error: ${e.message}`);
  } finally {
    $("power").disabled = false;
    refreshStatus();
  }
});

async function refreshIsos() {
  try {
    const list = await api("/isos");
    $("iso-count").textContent = `(${list.length})`;
    $("iso-list").innerHTML = list.map((i) => `
      <tr>
        <td class="mono">${esc(i.name)}</td>
        <td>${i.size_human}</td>
        <td><span class="badge ${i.type}">${i.type}</span></td>
        <td title="${esc(i.note || "")}">${i.boot_method}</td>
        <td><button class="btn-del" data-name="${esc(i.name)}" title="Eliminar">✕</button></td>
      </tr>`).join("");
  } catch (e) { /* daemon caído */ }
}

$("iso-list").addEventListener("click", async (e) => {
  const name = e.target.dataset?.name;
  if (!name || !confirm(`¿Eliminar ${name}?`)) return;
  await api(`/isos/${encodeURIComponent(name)}`, { method: "DELETE" });
  refreshIsos();
});

const dz = $("dropzone");
const fi = $("file-input");
dz.addEventListener("click", () => fi.click());
["dragenter", "dragover"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("over"); }));
dz.addEventListener("drop", (e) => uploadFiles(e.dataTransfer.files));
fi.addEventListener("change", () => uploadFiles(fi.files));

async function uploadFiles(files) {
  for (const f of files) {
    if (!/\.(iso|img)$/i.test(f.name)) { log(`ignorado: ${f.name} (no es .iso/.img)`); continue; }
    const fd = new FormData();
    fd.append("file", f, f.name);
    log(`subiendo ${f.name}…`);
    try {
      const info = await api("/isos/upload", { method: "POST", body: fd });
      log(`OK: ${info.name} → ${info.type} (${info.boot_method})`);
    } catch (e) {
      log(`error subiendo ${f.name}: ${e.message}`);
    }
  }
  fi.value = "";
  refreshIsos();
}

const logsEl = $("logs");
function log(msg) {
  logsEl.textContent += `${new Date().toLocaleTimeString()}  ${msg}\n`;
  logsEl.scrollTop = logsEl.scrollHeight;
}

const es = new EventSource("/api/logs/stream");
es.onmessage = (m) => {
  const { event, message } = JSON.parse(m.data);
  log(`[${event}] ${message}`);
};

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

refreshStatus();
refreshIsos();
setInterval(refreshStatus, 3000);
