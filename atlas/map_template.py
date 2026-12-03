"""Offline D3 map template. export.py injects D3 and the data; everything else lives here."""
TEMPLATE = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Atlas: quién paga y quién espera</title>
<style>
  :root { --bg:#202820; --panel:#2a332b; --text:#f2efe5; --muted:#a4ae9c; --line:#414b40; }
  * { box-sizing:border-box; }
  html, body { margin:0; height:100%; background:var(--bg); color:var(--text);
    font:15px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; overflow:hidden; }
  #top { position:absolute; left:32px; top:24px; z-index:2; pointer-events:none; }
  #top h1 { margin:0; font-size:26px; font-weight:700; color:#fff; }
  #top p { margin:4px 0 0; color:var(--muted); font-size:14px; }
  #controls { position:absolute; left:24px; right:24px; bottom:20px; z-index:2; display:flex; gap:8px; flex-wrap:wrap; align-items:center; padding:12px; background:#202820; border-top:1px solid var(--line); }
  .chip { background:var(--panel); border:1px solid var(--line); color:var(--text); padding:6px 12px; border-radius:999px;
    cursor:pointer; font-size:13px; user-select:none; }
  .chip.off { color:var(--muted); opacity:.55; }
  .chip.sw::before { content:""; display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:7px; vertical-align:-1px; background:var(--c); }
  #search { background:var(--panel); border:1px solid var(--line); color:var(--text); padding:6px 12px; border-radius:999px; font-size:13px; width:180px; outline:none; }
  #legend { position:absolute; right:24px; top:24px; z-index:2; color:var(--muted); font-size:12px; max-width:270px; background:var(--bg); padding:6px 10px; }
  #legend summary { cursor:pointer; text-align:right; }
  #legend p { line-height:1.6; }
  #card { position:absolute; right:32px; top:24px; width:380px; max-height:calc(100% - 120px); overflow:auto; z-index:3;
    background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:18px 20px; display:none; }
  #card.show { display:block; }
  #card h2 { margin:0 0 2px; font-size:20px; color:#fff; }
  #card .sub { color:var(--muted); font-size:13px; margin-bottom:12px; }
  #card dl { margin:0; display:grid; grid-template-columns:118px 1fr; gap:6px 10px; font-size:13px; }
  #card dt { color:var(--muted); }
  #card dd { margin:0; }
  #card .grid { margin-top:12px; border-top:1px solid var(--line); padding-top:10px; }
  #card .grid h3 { margin:0 0 6px; font-size:13px; color:#fff; font-weight:700; }
  #card .q { font-size:13px; margin:0 0 6px; }
  #card .q b { color:var(--muted); font-weight:600; }
  #card .src { margin-top:10px; font-size:12px; color:var(--muted); border-top:1px solid var(--line); padding-top:8px; }
  #card .pin { position:absolute; right:14px; top:12px; color:var(--muted); font-size:12px; }
  .view { position:absolute; inset:0; }
  .nd { font-size:11px; }
  svg text { pointer-events:none; }
  .lbl { fill:var(--text); font-size:11px; paint-order:stroke; stroke:var(--bg); stroke-width:3px; stroke-linejoin:round; }
  .hub { fill:var(--muted); font-size:12px; font-weight:700; letter-spacing:.02em; paint-order:stroke; stroke:var(--bg); stroke-width:4px; }
  .hub.met { fill:#c9ceb8; }
  #stats { position:absolute; left:32px; top:30px; z-index:2; color:var(--muted); font-size:12px; pointer-events:none; }
  select.chip { appearance:none; outline:none; }
  #card .facts { width:100%; border-collapse:collapse; font-size:12.5px; }
  #card .facts td { padding:4px 4px 4px 0; vertical-align:top; border-bottom:1px solid var(--line); }
  #card .facts td.v { color:#fff; white-space:nowrap; text-align:right; padding-left:8px; }
  #card .facts a, #card .voice a { color:var(--muted); }
  #card .badge { display:inline-block; font-size:10.5px; padding:0 6px; border-radius:999px; border:1px solid var(--line); color:var(--muted); margin-left:4px; white-space:nowrap; }
  #card .badge.ok { color:#fff; border-color:#a4ae9c; }
  #card .voice { font-size:12.5px; margin:0 0 8px; }
  #card .voice .who { color:var(--muted); font-size:11.5px; }
  #card details summary { cursor:pointer; color:var(--muted); font-size:12px; margin-top:4px; }
  #card .quote { color:var(--muted); font-style:italic; font-size:11.5px; margin:2px 0 0; }
  .lbl.actor { fill:var(--muted); font-size:10px; }
  @media (max-width:640px) {
    #controls { left:12px; bottom:12px; max-width:calc(100% - 24px); gap:5px; }
    #legend { display:none; }
    #card { right:12px; top:12px; width:calc(100% - 24px); max-height:55%; }
    #stats { left:12px; top:16px; font-size:10px; }
    .chip { font-size:11px; padding:5px 8px; }
    #search { width:140px; }
  }
</style>
</head>
<body>
<div id="viewMap" class="view on">
<div id="controls">
  <input id="search" placeholder="Buscar nodo" aria-label="Buscar nodo">
  <select class="chip" id="segmentFilter" aria-label="Filtrar segmento"><option value="all">Todos los segmentos</option></select>
  <button class="chip" id="resetView" type="button">Centrar mapa</button>
  <span class="chip sw" data-outcome="sustained" style="--c:#ffffff">sostenida</span>
  <span class="chip sw" data-outcome="open" style="--c:#c9ceb8">abierta</span>
  <span class="chip sw" data-outcome="acquired" style="--c:#8f9a82">adquirida</span>
  <span class="chip sw" data-outcome="closed" style="--c:#4b5849">cerrada</span>
  <span class="chip" id="tMethods">métodos</span>
  <span class="chip" id="tPairs">pares comparados</span>
  <span class="chip" id="tRelations">dueños y compras</span>
  <span class="chip" id="tPeople">personas</span>
  <span class="chip off" id="tVerdict">borde por veredicto</span>
  <button class="chip" id="focusPanel" type="button">Panel IROS</button>
  <select class="chip" id="layerFilter" aria-label="Filtrar origen de la evidencia">
    <option value="all">todas las fuentes</option>
    <option value="filing">solo registro auditado</option>
    <option value="company">lo que dice la empresa</option>
    <option value="press">prensa</option>
    <option value="analyst">analistas</option>
    <option value="operator">quien lo opera</option>
    <option value="research_notes">notas de investigación</option>
  </select>
</div>
<div id="stats"></div>
<details id="legend"><summary>Cómo leer el mapa</summary><p>Tamaño: capital verificado.<br>Borde punteado: capital sin dato.<br>Rombo: dueño o comprador.<br>Círculo rojo: persona.<br>Cuadrado azul: evento.</p><p>Selecciona un segmento o acerca el mapa para leer los nombres. Pulsa un nodo para fijar su ficha.</p></details>
<div id="card"><span class="pin" id="pin"></span><div id="cardBody"></div></div>
<svg id="map"></svg>
</div>
<script>/*__D3__*/</script>
<script>
const CODE_LABELS = /*__CODE_LABELS__*/;
const codeLabel = value => CODE_LABELS[value] ?? value;
const DATA = /*__DATA__*/;
const OUTCOME_FILL = { sustained:"#ffffff", open:"#c9ceb8", acquired:"#8f9a82", closed:"#4b5849" };
const VERDICT_STROKE = { pass:"#60c893", partial:"#e9bc5b", "fail":"#eb766b", "insufficient":"#a4ae9c" };
const W = window.innerWidth, H = window.innerHeight;
const svg = d3.select("#map").attr("width", W).attr("height", H);
const root = svg.append("g");
let zoomLevel = 1, panelMode = false;
const zoom = d3.zoom().scaleExtent([0.4, 3]).on("zoom", e => {
  zoomLevel = e.transform.k;
  root.attr("transform", e.transform);
  updateLabels();
});
svg.call(zoom);

const nodes = DATA.nodes.map(d => ({...d}));
const links = DATA.links.map(d => ({...d}));
const byId = new Map(nodes.map(d => [d.id, d]));

// Segment hubs sit on a ring; method hubs on a wider ring, both fixed.
const segs = nodes.filter(d => d.kind === "segment");
const mets = nodes.filter(d => d.kind === "method");
const cx = W / 2, cy = H * 0.46;
segs.forEach((d, i) => { const a = (i / segs.length) * 2 * Math.PI - Math.PI / 2; d.fx = cx + Math.cos(a) * W * 0.32; d.fy = cy + Math.sin(a) * H * 0.29; });
mets.forEach((d, i) => { const a = (i / mets.length) * 2 * Math.PI - Math.PI / 2 + Math.PI / 8; d.fx = cx + Math.cos(a) * W * 0.37; d.fy = (cy - 20) + Math.sin(a) * H * 0.40; });

// Deterministic start: each company begins next to its segment hub, spread by index, so the layout is stable across reloads.
const perSeg = new Map();
segs.forEach(d => { d.x = d.fx; d.y = d.fy; });
nodes.filter(d => d.kind === "company").forEach(d => { const hub = byId.get(`seg:${d.segment}`); const k = perSeg.get(d.segment) || 0; perSeg.set(d.segment, k + 1);
  const a = k * 2.4; d.x = hub.fx + Math.cos(a) * (60 + 12 * k); d.y = hub.fy + Math.sin(a) * (60 + 12 * k); });

const capScale = d3.scaleSqrt().domain([1, 40000]).range([7, 34]);
const radius = d => d.kind === "company" ? (d.capital ? capScale(d.capital) : 7) : (d.kind === "segment" ? 5 : d.kind === "person" ? 9 : d.kind === "actor" ? 6 : 4);

// Owners and acquirers start next to the first company they relate to.
nodes.filter(d => ["actor", "person", "event"].includes(d.kind)).forEach((d, i) => {
  const l = links.find(l => l.kind === "relation" && (l.source === d.id || l.target === d.id));
  const other = l ? byId.get(l.source === d.id ? l.target : l.source) : null;
  d.x = (other && other.x ? other.x : cx) + 40 * Math.cos(i); d.y = (other && other.y ? other.y : cy) + 40 * Math.sin(i);
});
const S = DATA.stats;
d3.select("#stats").text(`${S.companies} empresas · ${S.people} personas · ${S.segments} segmentos · ${S.facts} evidencias visibles`);
d3.select("#segmentFilter").selectAll("option.segment").data(segs).join("option").attr("class", "segment")
  .attr("value", d => d.id).text(d => d.label);

let showMethods = false, showPairs = false, showRelations = true, showPeople = true, showVerdict = false, activeLayer = "all", activeSegment = "all";
const activeOutcomes = new Set(Object.keys(OUTCOME_FILL));
const visibleLink = l => (l.kind === "segment") || (l.kind === "method" && showMethods) || (l.kind === "pair" && showPairs) || (l.kind === "relation" && showRelations && (showPeople || (l.source.kind !== "person" && l.target.kind !== "person" && l.source.kind !== "event" && l.target.kind !== "event")));

const sim = d3.forceSimulation(nodes)
  .force("link", d3.forceLink(links).id(d => d.id)
    .distance(l => l.kind === "segment" ? 65 : l.kind === "method" ? 160 : l.kind === "relation" ? 55 : 140)
    .strength(l => l.kind === "segment" ? 0.9 : l.kind === "method" ? (showMethods ? 0.25 : 0) : l.kind === "relation" ? 0.6 : 0.03))
  .force("charge", d3.forceManyBody().strength(d => d.kind === "company" ? -260 : d.kind === "person" ? -100 : d.kind === "actor" ? -80 : -40).distanceMax(260))
  .force("collide", d3.forceCollide().radius(d => d.kind === "company" ? radius(d) + 18 : d.kind === "segment" ? 45 : d.kind === "person" ? 26 : d.kind === "actor" ? 16 : 30).iterations(2))
  .force("x", d3.forceX(d => d.kind === "company" && byId.get(`seg:${d.segment}`) ? byId.get(`seg:${d.segment}`).fx : cx).strength(d => d.kind === "company" ? 0.12 : 0.02))
  .force("y", d3.forceY(d => d.kind === "company" && byId.get(`seg:${d.segment}`) ? byId.get(`seg:${d.segment}`).fy : cy).strength(d => d.kind === "company" ? 0.12 : 0.02));
sim.stop(); for (let i = 0; i < 300; i++) sim.tick(); sim.alpha(0.05).restart();

const link = root.append("g").selectAll("line").data(links).join("line")
  .attr("stroke", l => l.kind === "pair" ? "#ffffff" : l.kind === "method" ? "#a4ae9c" : l.kind === "relation" ? "#c9ceb8" : "#414b40")
  .attr("stroke-width", l => l.kind === "pair" ? 1.6 : 1)
  .attr("stroke-dasharray", l => l.kind === "method" ? "4 4" : l.kind === "relation" ? "8 3" : null)
  .attr("opacity", l => l.kind === "pair" ? 0.9 : 0.8);

const node = root.append("g").selectAll("g").data(nodes).join("g")
  .call(d3.drag().on("start", (e, d) => { if (!e.active) sim.alphaTarget(0.3).restart(); if (["company", "actor", "person", "event"].includes(d.kind)) { d.fx = d.x; d.fy = d.y; } })
    .on("drag", (e, d) => { if (["company", "actor", "person", "event"].includes(d.kind)) { d.fx = e.x; d.fy = e.y; } })
    .on("end", (e, d) => { if (!e.active) sim.alphaTarget(0); if (["company", "actor", "person", "event"].includes(d.kind)) { d.fx = null; d.fy = null; } }));

node.filter(d => d.kind === "company").append("circle")
  .attr("r", radius)
  .attr("fill", d => OUTCOME_FILL[d.outcome] || "#a4ae9c")
  .attr("stroke", d => d.outcome === "closed" ? "#a4ae9c" : "#202820")
  .attr("stroke-width", 1.5)
  .attr("stroke-dasharray", d => d.capital ? null : "3 3")
  .style("cursor", "pointer");
node.filter(d => d.kind === "segment").append("circle").attr("r", 5).attr("fill", "#202820").attr("stroke", "#a4ae9c").attr("stroke-width", 1.5);
node.filter(d => d.kind === "method").append("circle").attr("r", 4).attr("fill", "#a4ae9c");
node.filter(d => d.kind === "actor").append("rect").attr("x", -5).attr("y", -5).attr("width", 10).attr("height", 10)
  .attr("transform", "rotate(45)").attr("fill", "#202820").attr("stroke", "#c9ceb8").attr("stroke-width", 1.3).style("cursor", "pointer");
node.filter(d => d.kind === "actor").append("text").attr("class", "lbl actor").attr("dy", 18).attr("text-anchor", "middle").text(d => d.id);
node.filter(d => d.kind === "person").append("circle").attr("r", 9).attr("fill", "#bd775e").attr("stroke", "#f2efe5").attr("stroke-width", 1.5).style("cursor", "pointer");
node.filter(d => d.kind === "event").append("rect").attr("x", -8).attr("y", -8).attr("width", 16).attr("height", 16).attr("fill", "#6b9296").style("cursor", "pointer");
node.filter(d => ["person", "event"].includes(d.kind)).append("text").attr("class", "lbl").attr("dy", 23).attr("text-anchor", "middle").text(d => d.id);

const short = name => name.replace(/\s*\(.*\)\s*/, "");
node.filter(d => d.kind === "company").append("text").attr("class", "lbl").attr("dy", d => radius(d) + 13).attr("text-anchor", "middle").text(d => short(d.id));
node.filter(d => d.kind === "segment").append("text").attr("class", "hub").attr("dy", -20).attr("text-anchor", "middle").text(d => d.label.toUpperCase());
node.filter(d => d.kind === "segment").select("text").each(function(d) {
  const words = d.label.toUpperCase().split(' '), lines = [''];
  words.forEach(word => {
    const i = lines.length - 1;
    if (lines[i].length + word.length > 21) lines.push(word);
    else lines[i] += (lines[i] ? ' ' : '') + word;
  });
  d3.select(this).text(null).attr('dy', null).selectAll('tspan').data(lines).join('tspan')
    .attr('x', 0).attr('dy', (line, i) => i === 0 ? -20 : 14).text(line => line);
});
node.filter(d => d.kind === "method").append("text").attr("class", "hub met").style("fill", d => d.no_capital ? "#ffffff" : null).attr("dy", -10).attr("text-anchor", "middle").text(d => `${d.num}. ${d.label}`);

sim.on("tick", () => {
  nodes.forEach(d => { if (["company", "actor", "person", "event"].includes(d.kind)) { d.x = Math.max(40, Math.min(W - 40, d.x)); d.y = Math.max(90, Math.min(H - 150, d.y)); } });
  link.attr("x1", l => l.source.x).attr("y1", l => l.source.y).attr("x2", l => l.target.x).attr("y2", l => l.target.y);
  node.attr("transform", d => `translate(${d.x},${d.y})`);
});

// Card
const card = d3.select("#card"), body = d3.select("#cardBody");
let pinned = null;
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = v => v == null || v === "" ? '<span style="color:#a4ae9c">sin dato</span>' : esc(codeLabel(v));
const money = v => v == null ? fmt(null) : `${d3.format(",")(v)} millones USD`;
const FIELD = {
  capital_raised_musd: "Capital levantado", last_valuation_musd: "Última valuación", acquisition_price_musd: "Precio de compra",
  revenue_musd: "Ingresos", net_income_musd: "Utilidad neta", gross_margin_pct: "Margen bruto", units_sold: "Unidades vendidas",
  units_deployed: "Unidades desplegadas", unit_price_usd: "Precio por unidad", employees: "Empleados", founded_year: "Fundación",
  end_year: "Fin", years_to_first_paying_customer: "Años al primer cliente que paga", gov_funding_musd: "Dinero público",
  market_size_musd: "Tamaño de mercado", market_cagr_pct: "Crecimiento anual del mercado", component_price_usd: "Precio de componente",
  acquisition_stake_pct: "Participación comprada", ipo_raise_musd: "Recaudado en la salida a bolsa",
  net_loss_mkrw_2022: "Pérdida neta 2022", net_loss_mkrw_2023: "Pérdida neta 2023",
  net_loss_mkrw_2024: "Pérdida neta 2024", net_loss_mkrw_2025: "Pérdida neta 2025",
  cumulative_net_loss_mkrw: "Pérdida neta acumulada", humanoid_revenue_share_pct: "Ingresos por humanoides",
  h_index: "Índice h", citations: "Citas académicas", papers: "Publicaciones", companies_founded: "Empresas fundadas",
  citation_count: "Citas académicas", portfolio_companies: "Empresas en la cartera", jpl_tenure_years: "Años en el JPL",
  prize_eur: "Premio", role_nasa: "Cargo en la NASA", role_texas_am: "Cargo en Texas A&M",
  years_investment_experience: "Años de experiencia en inversión",
};
const UNIT = { MUSD: "millones de dólares", MCNY: "millones de yuanes", MHKD: "millones de dólares de Hong Kong", MCHF: "millones de francos suizos", MEUR: "millones de euros",
  MKRW: "millones de wones", USD: "dólares", CNY: "yuanes", MXN: "pesos mexicanos", EUR: "euros", BRL: "reales brasileños", "%": "%", pct: "%", percent: "%",
  USD_per_12_month_deployment: "dólares por despliegue de 12 meses", year: "año", years: "años", year: "año", years: "años", weeks: "semanas", days: "días", machines: "máquinas", projects: "proyectos", clients: "clientes", use_cases: "" };
const WORD = {net:"neta",loss:"pérdida",revenue:"ingresos",share:"porcentaje",humanoid:"humanoides",ipo:"salida a bolsa",raise:"capital obtenido",unit:"unidad",price:"precio",capital:"capital",raised:"recaudado",customer:"cliente",research:"investigación",funding:"financiamiento",gov:"público",sold:"vendidas",units:"unidades",market:"mercado",size:"tamaño",growth:"crecimiento",employees:"empleados",countries:"países",citations:"citas académicas",papers:"publicaciones"};
const fieldLabel = f => FIELD[f] || f.replace(/_(musd|mcny|mhkd|mkrw|meur|usd|cny|mxn|pct)(_|$)/g, "$2").replace(/_20\d{2}$/, "").split("_").map(w => WORD[w] || w).join(" ").replace(/^./, c => c.toUpperCase());
const valueLabel = f => { const n = Number(f.value); const v = isNaN(n) ? esc(f.value) : d3.format(",")(n); const u = UNIT[f.unit] ?? esc(f.unit || ""); return u === "%" ? `${v}%` : `${v} ${u}`; };
const BADGE = { verified: ["cita verificada", true], number_on_page: ["cifra en la página", true], derived: ["derivada", false], internal_source: ["nota de investigación", true] };
const badge = f => { const b = BADGE[f.verification] || [f.verification, false]; return `<span class="badge ${b[1] ? "ok" : ""}" title="${esc(f.derivation || "")}">${b[0]}</span>`; };
const LAYERS = [["filing", "Registro auditado o folleto"], ["company", "Lo que dice la empresa"], ["press", "Lo que reporta la prensa"],
  ["analyst", "Lo que dicen analistas"], ["operator", "Lo que ve quien lo opera"], ["research_notes", "De las notas de investigación"]];
const REL = {founded:"Fundó",cofounded:"Cofundó",leads:"Dirige",professor_at:"Enseña en",researches_at:"Investiga en",invests_in:"Invierte en",board_member_of:"Consejo de",advises:"Asesora",moderates:"Modera",panelist_at:"Panelista en",alumnus_of:"Estudió en",worked_at:"Trabajó en"};
function factsTable(fs) {
  return `<table class="facts">${fs.map(f => `<tr><td>${esc(fieldLabel(f.field))}${f.as_of ? ` <span style="color:#a4ae9c">(${esc(f.as_of)})</span>` : ""}${badge(f)}
    ${f.url && f.url.startsWith("http") ? `<details><summary>fuente: ${esc(f.publisher || new URL(f.url).hostname)}</summary><p class="quote">"${esc(f.quote)}"</p><a href="${esc(f.url)}" target="_blank">abrir</a></details>` : `<div class="quote">${(/semana_\d+\.md/.test(f.url || "") && "notas de investigación internas, no públicas") || esc(f.url || "")}</div>`}</td>
    <td class="v">${valueLabel(f)}</td></tr>`).join("")}</table>`;
}
function layerBlocks(d) {
  return LAYERS.map(([layer, title]) => {
    if (activeLayer !== "all" && activeLayer !== layer) return "";
    const fs = (d.facts || []).filter(f => f.layer === layer), vs = (d.voices || []).filter(v => v.layer === layer);
    if (!fs.length && !vs.length) return "";
    return `<div class="grid"><h3>${title}</h3>${fs.length ? factsTable(fs) : ""}
      ${vs.map(v => `<p class="voice">${esc(v.claim)}<br><span class="who">${esc(v.publisher || "")}${v.url ? ` · <a href="${esc(v.url)}" target="_blank">fuente</a>` : ""}</span>${badge(v)}</p>`).join("")}</div>`;
  }).join("") || `<div class="grid"><h3>Cifras</h3>${fmt(null)}</div>`;
}
function render(d) {
  if (d.kind === "segment") {
    body.html(`<h2>${esc(d.label)}</h2><div class="sub">segmento · ${d.count} empresas</div>
      ${(d.summaries || []).flatMap(x => x.split(/\n\s*\n/)).map(x => x.startsWith('### ')
        ? `<h3>${esc(x.slice(4))}</h3>` : `<p class="q">${esc(x)}</p>`).join("")}
      ${layerBlocks(d)}`);
    return;
  }
  if (d.kind === "method") { body.html(`<h2>${d.num}. ${esc(d.label)}</h2><div class="sub">${d.no_capital ? "no pide capital" : "pide capital"}</div><dl><dt>Qué pide</dt><dd>${fmt(d.requires)}</dd></dl>`); return; }
  const rel = (d.relations || []).map(r => `<p class="q"><b>${esc(REL[r.type] || r.type.replace(/_/g, " "))}</b> ${esc(r.target)}</p>`).join("");
  if (d.kind === "person") {
    body.html(`<h2>${esc(d.id)}</h2><div class="sub">persona · ${fmt(d.role)}</div>
      <dl><dt>Afiliación</dt><dd>${fmt(d.affiliation)}</dd><dt>Influencia</dt><dd>${fmt(d.influence)}</dd>
      <dt>Empresas</dt><dd>${(d.companies || []).map(esc).join(", ") || fmt(null)}</dd></dl>
      ${d.bio ? `<p class="q">${esc(d.bio)}</p>` : ""}${rel}${layerBlocks(d)}`);
    return;
  }
  if (d.kind === "event") { body.html(`<h2>${esc(d.id)}</h2><div class="sub">evento</div>${rel}${layerBlocks(d)}`); return; }
  if (d.kind === "actor") {
    body.html(`<h2>${esc(d.id)}</h2><div class="sub">dueño, comprador o socio</div>${rel}${layerBlocks(d)}`);
    return;
  }
  const g = d.grid || {};
  const methodsTxt = (d.method_ids || []).filter(m => DATA.methods[m]).map(m => `${m}. ${esc(DATA.methods[m])}`).join("<br>");
  body.html(`
    <h2>${esc(d.id)}</h2>
    <div class="sub">${esc(d.segment_label)} · ${esc(codeLabel(d.outcome || "sin resultado"))}${d.country ? " · " + esc(d.country) : ""}${d.status ? " · " + esc(codeLabel(d.status)) : ""}</div>
    <dl>
      <dt>Quién paga</dt><dd>${fmt(d.who_pays)}</dd>
      ${d.business_model ? `<dt>Modelo</dt><dd>${esc(d.business_model)}</dd>` : ""}
      <dt>Capital</dt><dd>${money(d.capital)}</dd>
      <dt>Años al primer cliente</dt><dd>${fmt(d.years)}</dd>
      <dt>Fundación</dt><dd>${fmt(d.founded)}</dd>
      <dt>Cómo compró tiempo</dt><dd>${methodsTxt || fmt(null)}</dd>
    </dl>
    <div class="grid"><h3>Rejilla</h3>
      <p class="q"><b>Plazo que exige la unidad.</b> ${fmt(g.q1_time)}</p>
      <p class="q"><b>La venta se repite.</b> ${fmt(g.q2_repeat_sale)}</p>
      <p class="q"><b>Sustituto.</b> ${fmt(g.q3_substitute)}</p>
      <p class="q"><b>Veredicto.</b> ${fmt(g.verdict)}</p>
      <p class="q"><b>Margen.</b> ${fmt(g.q4_margin)}</p>
    </div>
    ${layerBlocks(d)}
    ${(d.products || []).length ? `<div class="grid"><h3>Productos</h3>${d.products.map(p => `<p class="q"><b>${esc(p.name)}</b> ${p.price_usd ? d3.format(",")(p.price_usd) + " USD" : fmt(null)}${p.notes ? ` <span style="color:#a4ae9c">${esc(p.notes)}</span>` : ""}</p>`).join("")}</div>` : ""}
    ${rel ? `<div class="grid"><h3>Dueños, compras y socios</h3>${rel}</div>` : ""}
    ${(d.gaps || []).length ? `<div class="grid"><h3>Lo que no se encontró</h3>${d.gaps.map(x => `<p class="q">${esc(x)}</p>`).join("")}</div>` : ""}
    ${d.notes ? `<div class="src">${esc(d.notes)}</div>` : ""}`);
}
function neighborsOf(d) {
  const s = new Set([d.id]);
  links.forEach(l => { if (!visibleLink(l)) return; if (l.source.id === d.id) s.add(l.target.id); if (l.target.id === d.id) s.add(l.source.id); });
  return s;
}
function focus(d) {
  const n = d ? neighborsOf(d) : null;
  node.attr("opacity", x => !n || n.has(x.id) ? 1 : 0.18);
  link.attr("opacity", l => !visibleLink(l) ? 0 : (!n || (n.has(l.source.id) && n.has(l.target.id)) ? (l.kind === "pair" ? 0.95 : 0.8) : 0.06));
  updateLabels(d);
}
function updateLabels(focused = pinned) {
  const neighbors = focused ? neighborsOf(focused) : null;
  const query = d3.select('#search').property('value').trim().toLowerCase();
  node.selectAll('.lbl').style('display', d =>
    panelMode || activeSegment !== 'all' || zoomLevel >= 1.6 || (neighbors && neighbors.has(d.id)) ||
    (query && d.id.toLowerCase().includes(query)) ? null : 'none');
  node.filter(d => d.kind === 'segment').select('.hub').style('display', activeSegment === 'all' ? null : 'none');
}
node.on("mouseenter", (e, d) => { if (pinned) return; render(d); card.classed("show", true); focus(d); })
    .on("mouseleave", () => { if (pinned) return; card.classed("show", false); focus(null); })
    .on("click", (e, d) => { e.stopPropagation(); if (pinned === d) { pinned = null; card.classed("show", false); focus(null); d3.select("#pin").text(""); return; } pinned = d; render(d); card.classed("show", true); focus(d); d3.select("#pin").text("fijado, clic para soltar"); });
svg.on("click", () => { pinned = null; card.classed("show", false); focus(null); d3.select("#pin").text(""); });

// Controls
function applyFilters() {
  const q = d3.select("#search").property("value").trim().toLowerCase();
  const layerOk = d => activeLayer === "all" || (d.facts || []).some(f => f.layer === activeLayer) || (d.voices || []).some(v => v.layer === activeLayer);
  const inSegment = d => activeSegment === 'all' || (d.kind === 'company' && 'seg:' + d.segment === activeSegment)
    || (d.kind === 'segment' && d.id === activeSegment)
    || ((["actor", "method", "person", "event"].includes(d.kind)) && links.some(l =>
      (l.source.id === d.id && 'seg:' + l.target.segment === activeSegment) ||
      (l.target.id === d.id && 'seg:' + l.source.segment === activeSegment)));
  const shown = d => inSegment(d) && (d.kind === "company" ? activeOutcomes.has(d.outcome) && layerOk(d)
    : d.kind === "method" ? showMethods : d.kind === "actor" ? showRelations : ["person", "event"].includes(d.kind) ? showPeople : true);
  node.style("display", d => shown(d) ? null : "none");
  const selectedHub = byId.get(activeSegment);
  d3.select('#stats').text(selectedHub
    ? `${selectedHub.label} · ${nodes.filter(d => d.kind === 'company' && shown(d)).length} empresas visibles`
    : `${S.companies} empresas · ${S.people} personas · ${S.segments} segmentos · ${S.facts} evidencias visibles`);
  node.filter(d => d.kind === "company").select("circle").attr("stroke", d => q && d.id.toLowerCase().includes(q) ? "#ffffff" : showVerdict ? (VERDICT_STROKE[d.grid?.verdict_class] || VERDICT_STROKE["insufficient"]) : (d.outcome === "closed" ? "#a4ae9c" : "#202820")).attr("stroke-width", d => q && d.id.toLowerCase().includes(q) ? 3 : showVerdict ? 2.5 : 1.5);
  link.style("display", l => visibleLink(l) && shown(l.source) && shown(l.target) ? null : "none");
  sim.force("link").strength(l => l.kind === "segment" ? 0.9 : l.kind === "method" ? (showMethods ? 0.25 : 0) : l.kind === "relation" ? 0.6 : 0.03);
  sim.alpha(0.5).restart();
  updateLabels();
}
d3.selectAll(".chip.sw").on("click", function () { const o = this.dataset.outcome; if (activeOutcomes.has(o)) activeOutcomes.delete(o); else activeOutcomes.add(o); d3.select(this).classed("off", !activeOutcomes.has(o)); applyFilters(); });
d3.select("#tMethods").classed("off", true).on("click", function () { showMethods = !showMethods; d3.select(this).classed("off", !showMethods); applyFilters(); });
d3.select("#tVerdict").on("click", function () { showVerdict = !showVerdict; d3.select(this).classed("off", !showVerdict); applyFilters(); });
d3.select("#tPairs").classed('off', true).on("click", function () { showPairs = !showPairs; d3.select(this).classed("off", !showPairs); applyFilters(); });
d3.select("#search").on("input", applyFilters);
d3.select("#tRelations").on("click", function () { showRelations = !showRelations; d3.select(this).classed("off", !showRelations); applyFilters(); });
d3.select("#tPeople").on("click", function () { showPeople = !showPeople; d3.select(this).classed("off", !showPeople); applyFilters(); });
d3.select("#focusPanel").on("click", () => focusPanel());
d3.select("#layerFilter").on("change", function () { activeLayer = this.value; if (pinned) render(pinned); applyFilters(); });
d3.select('#segmentFilter').on('change', function() {
  activeSegment = this.value;
  pinned = null; card.classed('show', false); focus(null);
  applyFilters();
  const hub = byId.get(activeSegment);
  svg.call(zoom.transform, hub ? d3.zoomIdentity.translate(W / 2 - hub.x * 1.7, H * .43 - hub.y * 1.7).scale(1.7) : d3.zoomIdentity);
});
d3.select('#resetView').on('click', () => {
  releasePanel();
  activeSegment = 'all'; d3.select('#segmentFilter').property('value', 'all');
  pinned = null; card.classed('show', false); focus(null); applyFilters(); svg.call(zoom.transform, d3.zoomIdentity);
});
// URL parameters: ?methods=1 shows the method layer, ?focus=<company> pins its card on load.
const params = new URLSearchParams(location.search);
if (params.get("methods") === "1") { showMethods = true; d3.select("#tMethods").classed("off", false); }
applyFilters();
const focusName = params.get("focus");
if (focusName && byId.has(focusName)) { const d = byId.get(focusName); pinned = d; render(d); card.classed("show", true); focus(d); d3.select("#pin").text("fijado, clic para soltar"); }
function releasePanel() {
  if (!panelMode) return;
  panelMode = false;
  nodes.forEach(d => { if (d._panelFixed) { d.fx = null; d.fy = null; d._panelFixed = false; } });
  node.style("display", null); link.style("display", null);
  node.selectAll("text").text(d => d.kind === "company" ? short(d.id) : (d.label && d.kind === "segment" ? d.label.toUpperCase() : (d.kind === "method" ? `${d.num}. ${d.label}` : d.id)));
  applyFilters(); sim.alpha(0.6).restart();
}
function focusPanel() {
  const event = byId.get(DATA.panel_event);
  if (!event) { d3.select("#stats").text("El panel IROS todavía no está en el archivo."); return; }
  releasePanel();
  showPeople = true; showRelations = true; activeSegment = 'all';
  d3.select("#tPeople").classed("off", false); d3.select("#tRelations").classed("off", false);
  d3.select('#segmentFilter').property('value', 'all');
  // Radial layout: the event in the centre, its people on a ring, each person's companies and
  // institutions on an outer ring next to that person. Everything else is hidden while focused.
  const isRel = l => l.kind === 'relation';
  const people = [...new Set(links.filter(l => isRel(l) && (l.source.id === event.id || l.target.id === event.id))
    .map(l => l.source.id === event.id ? l.target.id : l.source.id))].sort();
  const angle = new Map(people.map((id, i) => [id, (i / people.length) * 2 * Math.PI - Math.PI / 2]));
  const outer = new Map();
  links.filter(l => isRel(l) && (angle.has(l.source.id) || angle.has(l.target.id))).forEach(l => {
    const p = angle.has(l.source.id) ? l.source.id : l.target.id, o = p === l.source.id ? l.target.id : l.source.id;
    if (o === event.id || angle.has(o)) return;
    if (!outer.has(o)) outer.set(o, []);
    outer.get(o).push(angle.get(p));
  });
  // Reserve room for the card only on wide screens; on phones the card overlays the map.
  const wide = W > 900, mapW = wide ? W - 440 : W, usableH = wide ? H : H - 260;
  const side = Math.max(220, Math.min(mapW, usableH));
  const cxp = mapW / 2 + (wide ? 20 : 0), cyp = wide ? H * 0.5 : 60 + usableH / 2, R1 = side * 0.24, R2 = side * 0.43;
  const place = (d, x, y) => { d.fx = x; d.fy = y; d.x = x; d.y = y; d._panelFixed = true; };
  place(event, cxp, cyp);
  people.forEach(id => { const a = angle.get(id); place(byId.get(id), cxp + R1 * Math.cos(a), cyp + R1 * Math.sin(a)); });
  // Spread outer nodes that share a person so their labels do not pile up.
  const byPerson = new Map();
  [...outer.entries()].forEach(([id, as]) => { const a = Math.atan2(d3.mean(as.map(Math.sin)), d3.mean(as.map(Math.cos)));
    const k = Math.round(a * 100); if (!byPerson.has(k)) byPerson.set(k, []); byPerson.get(k).push([id, a]); });
  const step = (2 * Math.PI / Math.max(people.length, 1)) * 0.8;
  byPerson.forEach(list => list.forEach(([id, a], i) => {
    const off = list.length > 1 ? (i - (list.length - 1) / 2) * Math.min(0.22, 1.5 * step / list.length) : 0;
    const r = R2 + (i % 3) * 30;
    place(byId.get(id), cxp + r * Math.cos(a + off), cyp + r * Math.sin(a + off));
  }));
  const nearby = new Set([event.id, ...people, ...outer.keys()]);
  panelMode = true; updateLabels();
  node.style("display", d => nearby.has(d.id) ? null : "none").attr("opacity", 1);
  link.style("display", l => isRel(l) && nearby.has(l.source.id) && nearby.has(l.target.id) ? null : "none").attr("opacity", 0.75);
  const trim = t => t.length > 26 ? t.slice(0, 24) + "…" : t;
  node.filter(d => nearby.has(d.id)).selectAll("text").text(d => trim(d.kind === "company" ? short(d.id) : d.id));
  sim.alpha(0.3).restart();
  svg.transition().duration(500).call(zoom.transform, d3.zoomIdentity);
  pinned = event; render(event); card.classed('show', wide);  // on phones the card opens on tap
}
if (params.get('panel') === 'iros') focusPanel();

</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()


def localized_template(lang='en'):
    """Translate static map labels before inserting data or the D3 library."""
    import json
    from .codes import CODE_LABELS_ES, CODE_LABELS_EN
    template = TEMPLATE.replace('/*__CODE_LABELS__*/', json.dumps(CODE_LABELS_ES if lang == 'es' else CODE_LABELS_EN, ensure_ascii=False))
    if lang == 'es':
        return template
    import re
    from .i18n import TRANSLATIONS

    labels = dict(TRANSLATIONS)
    labels.update(MAP_LABELS)
    html = template.replace('lang="es"', 'lang="en"')
    # HTML text and accessibility labels are display-only, including HTML in JS templates.
    def text_node(match):
        text = match.group(1)
        return '>' + labels.get(text, text) + '<'
    html = re.sub(r'>([^<>]+)<', text_node, html)
    for attribute in ('placeholder', 'aria-label'):
        html = re.sub(attribute + r'="([^"]+)"',
                      lambda match: attribute + '="' + labels.get(match.group(1), match.group(1)) + '"', html)
    # Values in presentation dictionaries and stand-alone messages, excluding enum keys.
    internal = {'pasa', 'parcial', 'no pasa', 'sin base', 'sostenida', 'abierta', 'adquirida',
                'cerrada', 'registro', 'empresa', 'prensa', 'analista', 'operador', 'entregable'}
    for source, target in labels.items():
        if source in internal:
            continue
        quoted = '"' + source + '"'
        html = re.sub(re.escape(quoted) + r'(?!\s*:)', lambda _: '"' + target.replace('"', '\\"') + '"', html)
    html = re.sub(r'const WORD = \{[^;]+;', 'const WORD = {};', html)
    for year in range(2022, 2026):
        html = html.replace(f'Pérdida neta {year}', f'Net loss {year}')
    for source, target in MAP_FRAGMENTS.items():
        html = html.replace(source, target)
    return html


MAP_LABELS = {'Atlas: quién paga y quién espera': 'Atlas: who pays and who waits',
 'Buscar nodo': 'Search nodes',
 'Filtrar segmento': 'Filter segment',
 'Todos los segmentos': 'All segments',
 'Centrar mapa': 'Center map',
 'sostenida': 'self-supporting',
 'abierta': 'open',
 'adquirida': 'acquired',
 'cerrada': 'closed',
 'métodos': 'methods',
 'pares comparados': 'comparison pairs',
 'dueños y compras': 'owners and acquisitions',
 'borde por veredicto': 'border by verdict',
 'Panel IROS': 'IROS panel',
 'Filtrar origen de la evidencia': 'Filter evidence origin',
 'todas las fuentes': 'all sources',
 'solo registro auditado': 'audited filings only',
 'lo que dice la empresa': 'what the company says',
 'prensa': 'press',
 'analistas': 'analysts',
 'quien lo opera': 'operators',
 'notas de investigación': 'research notes',
 'nota de investigación': 'research note',
 'De las notas de investigación': 'From the research notes',
 'notas de investigación internas, no públicas': 'internal research notes, not public',
 'Cómo leer el mapa': 'How to read the map',
 'Tamaño: capital verificado.': 'Size: verified capital.',
 'Borde punteado: capital sin dato.': 'Dotted border: capital unknown.',
 'Rombo: dueño o comprador.': 'Diamond: owner or buyer.',
 'Círculo rojo: persona.': 'Red circle: person.',
 'Cuadrado azul: evento.': 'Blue square: event.',
 'Selecciona un segmento o acerca el mapa para leer los nombres. Pulsa un nodo para fijar su ficha.': 'Select '
                                                                                                      'a '
                                                                                                      'segment '
                                                                                                      'or '
                                                                                                      'zoom '
                                                                                                      'in to '
                                                                                                      'read '
                                                                                                      'names. '
                                                                                                      'Click '
                                                                                                      'a '
                                                                                                      'node '
                                                                                                      'to '
                                                                                                      'pin '
                                                                                                      'its '
                                                                                                      'details.',
 'Capital levantado': 'Capital raised',
 'Precio de compra': 'Acquisition price',
 'Empleados': 'Employees',
 'Fin': 'End',
 'Años al primer cliente que paga': 'Years to first paying customer',
 'Dinero público': 'Public funding',
 'Precio de componente': 'Component price',
 'Participación comprada': 'Acquired stake',
 'Recaudado en la salida a bolsa': 'Capital raised at IPO',
 'Ingresos por humanoides': 'Humanoid revenue',
 'Lo que reporta la prensa': 'What the press reports',
 'Lo que dicen analistas': 'What analysts say',
 'abrir': 'open',
 'fuente': 'source',
 'Cifras': 'Figures',
 'no pide capital': 'requires no capital',
 'pide capital': 'requires capital',
 'Afiliación': 'Affiliation',
 'Influencia': 'Influence',
 'evento': 'event',
 'dueño, comprador o socio': 'owner, buyer or partner',
 'sin resultado': 'no outcome',
 'Quién paga': 'Who pays',
 'Años al primer cliente': 'Years to first customer',
 'Cómo compró tiempo': 'How it bought time',
 'Plazo que exige la unidad.': 'Time required to support the unit.',
 'La venta se repite.': 'The sale repeats.',
 'Sustituto.': 'Substitute.',
 'Veredicto.': 'Verdict.',
 'Margen.': 'Margin.',
 'Productos': 'Products',
 'Dueños, compras y socios': 'Owners, acquisitions and partners',
 'Lo que no se encontró': 'What was not found',
 'fijado, clic para soltar': 'pinned, click to release',
 'El panel IROS todavía no está en el archivo.': 'The IROS panel is not in the archive yet.'}

MAP_FRAGMENTS = {'} empresas · ': '} companies · ', '} personas · ': '} people · ', '} segmentos · ': '} segments · ', '} evidencias visibles': '} visible evidence records', '} empresas visibles': '} visible companies', 'segmento · ${': 'segment · ${', 'persona · ${': 'person · ${', 'fuente: ${': 'source: ${'}
