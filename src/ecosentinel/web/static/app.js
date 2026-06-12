// EcoSentinel Leaflet frontend — the map never reloads.

const map = L.map("map", { worldCopyJump: true }).setView([40.0, -105.35], 11);

const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "© OpenStreetMap",
}).addTo(map);

const esri = L.tileLayer(
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 19, attribution: "Esri World Imagery" }
);

L.control.layers({ "Street Map": osm, "Esri Satellite": esri }).addTo(map);
L.control.scale({ imperial: true }).addTo(map);

// --- AOI shape drawing ---
const drawnItems = new L.FeatureGroup().addTo(map);
const drawControl = new L.Control.Draw({
  position: "topleft",
  draw: {
    polygon: {
      allowIntersection: false,
      shapeOptions: { color: "#ff5722", weight: 2 },
    },
    rectangle: { shapeOptions: { color: "#ff5722", weight: 2 } },
    polyline: false,
    circle: false,
    circlemarker: false,
    marker: false,
  },
  edit: { featureGroup: drawnItems },
});
map.addControl(drawControl);

let aoiGeometry = null;

function normalizeGeometry(geom) {
  // Wrap longitudes drawn on a repeated world copy back into [-180, 180]
  const wrapLng = (lng) => ((lng + 540) % 360) - 180;
  geom.coordinates = geom.coordinates.map((ring) =>
    ring.map(([lng, lat]) => [wrapLng(lng), lat])
  );
  return geom;
}

function setAoi(layer) {
  drawnItems.clearLayers(); // one AOI at a time
  drawnItems.addLayer(layer);
  aoiGeometry = normalizeGeometry(layer.toGeoJSON().geometry);
  document.getElementById("aoiBadge").style.display = "flex";
  status("AOI shape set — search & imagery now clip to it.");
}

function clearAoi() {
  drawnItems.clearLayers();
  aoiGeometry = null;
  document.getElementById("aoiBadge").style.display = "none";
  status("AOI removed — using map frame.");
}

map.on(L.Draw.Event.CREATED, (e) => setAoi(e.layer));
map.on(L.Draw.Event.EDITED, (e) => {
  e.layers.eachLayer((l) => { aoiGeometry = l.toGeoJSON().geometry; });
});
map.on(L.Draw.Event.DELETED, () => {
  if (drawnItems.getLayers().length === 0) clearAoi();
});

let imageOverlay = null;

const $ = (id) => document.getElementById(id);
const status = (msg, isError = false) => {
  $("status").textContent = msg;
  $("status").style.color = isError ? "#ef9a9a" : "#ffcc80";
};

$("cloudMax").addEventListener("input", (e) => {
  $("cloudVal").textContent = e.target.value;
});

$("opacity").addEventListener("input", (e) => {
  $("opacityVal").textContent = e.target.value;
  if (imageOverlay) imageOverlay.setOpacity(e.target.value / 100);
});

$("clearBtn").addEventListener("click", () => {
  if (imageOverlay) {
    map.removeLayer(imageOverlay);
    imageOverlay = null;
  }
  demActive = false;
  $("overlayControls").style.display = "none";
});

$("clearAoiBtn").addEventListener("click", clearAoi);

// --- AOI import/export (GeoJSON) ---
$("downloadAoiBtn").addEventListener("click", () => {
  if (!aoiGeometry) return;
  const fc = {
    type: "FeatureCollection",
    features: [{ type: "Feature", properties: { source: "EcoSentinel" }, geometry: aoiGeometry }],
  };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(fc, null, 2)],
                                        { type: "application/geo+json" }));
  a.download = "ecosentinel_aoi.geojson";
  a.click();
  URL.revokeObjectURL(a.href);
});

$("aoiUpload").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    const gj = JSON.parse(await file.text());
    let geom = gj;
    if (gj.type === "FeatureCollection") geom = gj.features[0].geometry;
    else if (gj.type === "Feature") geom = gj.geometry;
    if (!["Polygon", "MultiPolygon"].includes(geom.type)) {
      throw new Error("File must contain a Polygon or MultiPolygon.");
    }
    drawnItems.clearLayers();
    const layer = L.geoJSON(geom, { style: { color: "#ff5722", weight: 2 } });
    layer.eachLayer((l) => drawnItems.addLayer(l));
    aoiGeometry = geom;
    document.getElementById("aoiBadge").style.display = "flex";
    map.fitBounds(drawnItems.getBounds(), { padding: [30, 30] });
    status(`AOI loaded from ${file.name} — search & analysis now clip to it.`);
  } catch (err) {
    status(`AOI file failed: ${err.message}`, true);
  }
  e.target.value = "";
});

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

async function apiError(resp) {
  // FastAPI 422s return detail as an array of objects — make it readable.
  try {
    const d = (await resp.json()).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d.map((e) => `${(e.loc || []).join(".")}: ${e.msg}`).join("; ");
    }
    return JSON.stringify(d);
  } catch {
    return resp.statusText;
  }
}

function currentBBox() {
  // If a shape is drawn, search/clip within its bounds; otherwise the map frame.
  // Zoomed-out views report longitudes beyond ±180 (world wrap) — clamp them.
  const b = aoiGeometry ? drawnItems.getBounds() : map.getBounds();
  return {
    west: +clamp(b.getWest(), -180, 180).toFixed(4),
    south: +clamp(b.getSouth(), -90, 90).toFixed(4),
    east: +clamp(b.getEast(), -180, 180).toFixed(4),
    north: +clamp(b.getNorth(), -90, 90).toFixed(4),
  };
}

$("searchBtn").addEventListener("click", async () => {
  const btn = $("searchBtn");
  btn.disabled = true;
  status("Searching Sentinel-2 catalog…");
  $("sceneList").innerHTML = "";

  try {
    const resp = await fetch("/analysis/scenes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_start: $("dateStart").value,
        date_end: $("dateEnd").value,
        max_cloud_cover: +$("cloudMax").value,
        max_items: 200,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const scenes = await resp.json();

    if (scenes.length === 0) {
      status("No scenes found. Widen dates or raise cloud limit.", true);
      return;
    }
    const nDates = new Set(scenes.map((s) => s.datetime.slice(0, 10))).size;
    const hint = nDates < 5
      ? ` Tip: only ${nDates} dates pass the ${$("cloudMax").value}% cloud filter — raise it to see more.`
      : "";
    status(`Found ${nDates} dates (${scenes.length} tiles).${hint}`);
    renderSceneList(scenes);
  } catch (err) {
    status(`Search failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

function renderSceneList(scenes) {
  // Group tiles by capture date — one card per date, mosaicked on load.
  const byDate = new Map();
  for (const s of scenes) {
    const date = s.datetime.slice(0, 10);
    if (!byDate.has(date)) byDate.set(date, { sceneId: s.scene_id, clouds: [], n: 0 });
    const g = byDate.get(date);
    g.clouds.push(s.cloud_cover);
    g.n += 1;
  }

  const list = $("sceneList");
  list.innerHTML = "";
  for (const [date, g] of byDate) {
    const avgCloud = g.clouds.reduce((a, b) => a + b, 0) / g.clouds.length;
    const card = document.createElement("div");
    card.className = "scene-card";
    card.innerHTML = `
      <div class="meta">
        <div class="date">📅 ${date}</div>
        <div class="cloud">☁️ ${avgCloud.toFixed(1)}% · ${g.n} tile${g.n > 1 ? "s" : ""}</div>
      </div>
      <button>Load</button>
    `;
    card.querySelector("button").addEventListener("click", (e) =>
      loadPreview(g.sceneId, date, e.target)
    );
    list.appendChild(card);
  }
}

// --- Time-lapse ---
let tlFrames = [];
let tlTimer = null;

$("timelapseBtn").addEventListener("click", async () => {
  const btn = $("timelapseBtn");
  btn.disabled = true;
  const res = +$("resolution").value;
  const interval = $("tlInterval").value;
  const slowWarning = interval === "day" ? " Daily over a long range is slow — be patient." : "";
  status(`Building ${interval}ly time-lapse at ${res} m…${slowWarning}`);

  try {
    const resp = await fetch("/analysis/timelapse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_start: $("dateStart").value,
        date_end: $("dateEnd").value,
        resolution: res,
        max_cloud_cover: +$("cloudMax").value,
        interval: interval,
        max_frames: 60,
        geometry: aoiGeometry,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const data = await resp.json();
    tlFrames = data.frames;
    if (tlFrames.length < 2) {
      status("Only one usable period found — widen the date range.", true);
      return;
    }

    $("frameSlider").max = tlFrames.length - 1;
    $("frameSlider").value = 0;
    $("timelapseControls").style.display = "flex";
    showFrame(0);
    status(`Time-lapse ready: ${tlFrames.length} frames ` +
           `(${data.n_dates_available} ${interval}s with imagery).`);
  } catch (err) {
    status(`Time-lapse failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

function showFrame(i) {
  const f = tlFrames[i];
  if (!f) return;
  const [w, s, e, n] = f.bounds;
  const url = `data:image/png;base64,${f.image_base64}`;
  if (imageOverlay) {
    imageOverlay.setUrl(url);
    imageOverlay.setBounds([[s, w], [n, e]]);
  } else {
    imageOverlay = L.imageOverlay(url, [[s, w], [n, e]], {
      opacity: +$("opacity").value / 100,
    }).addTo(map);
    $("overlayControls").style.display = "flex";
  }
  $("frameLabel").textContent = `${f.date} · ☁️ ${f.cloud_cover}%`;
}

$("frameSlider").addEventListener("input", (e) => showFrame(+e.target.value));

$("playBtn").addEventListener("click", () => {
  if (tlTimer) {
    clearInterval(tlTimer);
    tlTimer = null;
    $("playBtn").textContent = "▶ Play";
    return;
  }
  $("playBtn").textContent = "⏸ Pause";
  tlTimer = setInterval(() => {
    const slider = $("frameSlider");
    const next = (+slider.value + 1) % tlFrames.length;
    slider.value = next;
    showFrame(next);
  }, 900);
});

$("stopTlBtn").addEventListener("click", () => {
  if (tlTimer) { clearInterval(tlTimer); tlTimer = null; }
  $("playBtn").textContent = "▶ Play";
  $("timelapseControls").style.display = "none";
  tlFrames = [];
});

// --- NAIP 1m, DEM, downloads ---
let lastLoaded = null; // {scene_id, resolution} for GeoTIFF download

$("naipBtn").addEventListener("click", async () => {
  const btn = $("naipBtn");
  btn.disabled = true;
  status("Streaming 1 m NAIP aerial imagery…");
  try {
    const resp = await fetch("/analysis/naip-preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scene_id: "naip", bbox: currentBBox(), resolution: 10,
        geometry: aoiGeometry,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    showOverlayImage(d.image_base64, d.bounds);
    lastLoaded = null; // NAIP download not wired — hide button
    $("downloadBtn").style.display = "none";
    status(`NAIP loaded — flown ${d.capture_date}, ${d.width}×${d.height} px @ ~1 m.`);
  } catch (err) {
    status(`NAIP failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

let demActive = false;

map.on("click", async (e) => {
  if (!demActive) return;
  const { lat, lng } = e.latlng;
  const popup = L.popup({ closeButton: true })
    .setLatLng(e.latlng)
    .setContent("⛰️ querying elevation…")
    .openOn(map);
  try {
    const resp = await fetch("/analysis/elevation-point", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lat: lat, lon: lng, source: $("demSource").value }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    popup.setContent(
      `<b>${d.elevation_m.toLocaleString()} m</b> · ` +
      `<b>${d.elevation_ft.toLocaleString()} ft</b><br>` +
      `<small>${lat.toFixed(5)}, ${lng.toFixed(5)}<br>${d.source}</small>`
    );
  } catch (err) {
    popup.setContent(`No elevation data here.<br><small>${err.message}</small>`);
  }
});

async function loadDem(style) {
  const source = $("demSource").value;
  status(`Building ${style} from ${source === "3dep" ? "USGS 3DEP lidar" : "Copernicus"} DEM…`);
  try {
    const resp = await fetch("/analysis/dem", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(), geometry: aoiGeometry,
        style: style, source: source,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    showOverlayImage(d.image_base64, d.bounds);
    demActive = true;
    $("demResult").innerHTML =
      `${d.source}<br>elevation ${d.elevation_min_m} – ${d.elevation_max_m} m · mean ${d.elevation_mean_m} m` +
      `<br><b>💡 Click anywhere on the map to read elevation at that point.</b>`;
    status(`${style === "hillshade" ? "Hillshade" : "Elevation map"} loaded — click the map to query points.`);
  } catch (err) {
    status(`DEM failed: ${err.message}`, true);
  }
}
$("elevBtn").addEventListener("click", () => loadDem("elevation"));
$("hillBtn").addEventListener("click", () => loadDem("hillshade"));

async function downloadBlob(url, body, fallbackName) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(await apiError(resp));
  const blob = await resp.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const cd = resp.headers.get("Content-Disposition") || "";
  const m = cd.match(/filename="(.+)"/);
  a.download = m ? m[1] : fallbackName;
  a.click();
  URL.revokeObjectURL(a.href);
}

$("demDownloadBtn").addEventListener("click", async (e) => {
  e.target.disabled = true;
  status("Preparing DEM GeoTIFF…");
  try {
    await downloadBlob("/analysis/dem/download", {
      bbox: currentBBox(), geometry: aoiGeometry,
      style: "elevation", source: $("demSource").value,
    }, "ecosentinel_dem.tif");
    status("DEM GeoTIFF downloaded.");
  } catch (err) {
    status(`DEM download failed: ${err.message}`, true);
  } finally {
    e.target.disabled = false;
  }
});

$("downloadBtn").addEventListener("click", async (e) => {
  if (!lastLoaded) return;
  e.target.disabled = true;
  status("Preparing imagery GeoTIFF…");
  try {
    await downloadBlob("/analysis/download", {
      scene_id: lastLoaded.scene_id, bbox: currentBBox(),
      resolution: lastLoaded.resolution, geometry: aoiGeometry,
    }, "ecosentinel_imagery.tif");
    status("Imagery GeoTIFF downloaded — open it in QGIS/ArcGIS.");
  } catch (err) {
    status(`Download failed: ${err.message}`, true);
  } finally {
    e.target.disabled = false;
  }
});

// --- Watchtower ---
let monitorLayers = {};

$("monThresh").addEventListener("input", (e) => {
  $("monThreshVal").textContent = e.target.value;
});

$("createMonBtn").addEventListener("click", async () => {
  const name = $("monName").value.trim();
  if (!name) { status("Give the monitor a name first.", true); return; }
  const btn = $("createMonBtn");
  btn.disabled = true;
  status("Creating monitor — capturing baseline from recent imagery…");
  try {
    const resp = await fetch("/monitors", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: name,
        bbox: currentBBox(),
        geometry: aoiGeometry,
        index: $("monIndex").value,
        threshold_pct: +$("monThresh").value,
        webhook_url: $("monWebhook").value.trim() || null,
        alert_email: $("monEmail").value.trim() || null,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const mon = await resp.json();
    status(`Monitor "${mon.name}" armed — baseline ${mon.index_name.toUpperCase()} ` +
           `${mon.baseline_mean.toFixed(3)} from ${mon.baseline_date}.`);
    $("monName").value = "";
    await refreshMonitors();
  } catch (err) {
    status(`Monitor creation failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

const STATUS_BADGE = {
  ok: ["✅ OK", "#2e7d32"],
  alert: ["🚨 ALERT", "#c62828"],
  pending: ["⏳ pending", "#616161"],
  no_recent_imagery: ["☁️ no recent imagery", "#616161"],
};

async function refreshMonitors() {
  try {
    const resp = await fetch("/monitors");
    const monitors = await resp.json();
    const list = $("monitorList");
    list.innerHTML = "";
    for (const m of monitors) {
      const [label, color] = STATUS_BADGE[m.status] || [m.status, "#616161"];
      const card = document.createElement("div");
      card.className = "monitor-card";
      const lastChecked = m.last_checked
        ? new Date(m.last_checked).toLocaleString() : "never";
      card.innerHTML = `
        <div class="mon-head">
          <b>${m.name}</b>
          <span class="badge" style="background:${color}">${label}</span>
        </div>
        <div class="mon-meta">
          ${m.index_name.toUpperCase()} · alert at −${m.threshold_pct}% ·
          baseline ${m.baseline_mean.toFixed(3)} (${m.baseline_date})<br>
          last check: ${lastChecked}
          ${m.last_mean != null ? ` · current ${m.last_mean.toFixed(3)}` : ""}
        </div>
        <div class="mon-actions">
          <button class="check">Check now</button>
          <button class="show">Show</button>
          <button class="del">Delete</button>
        </div>
      `;
      card.querySelector(".check").addEventListener("click", async (e) => {
        e.target.disabled = true;
        status(`Checking "${m.name}" against newest imagery…`);
        try {
          const r = await fetch(`/monitors/${m.id}/check`, { method: "POST" });
          if (!r.ok) throw new Error(await apiError(r));
          const c = await r.json();
          if (c.alerted) {
            status(`🚨 ALERT: "${m.name}" dropped ${Math.abs(c.delta_pct)}%!`, true);
          } else if (c.status === "no_new_data") {
            status(`"${m.name}": no new imagery since last check (${c.scene_date}).`);
          } else if (c.status === "no_recent_imagery") {
            status(`"${m.name}": no clear scene in the last 14 days.`);
          } else {
            status(`"${m.name}" OK — ${c.scene_date}, change ${c.delta_pct > 0 ? "+" : ""}${c.delta_pct}%.`);
          }
          await refreshMonitors();
          await refreshAlerts();
        } catch (err) {
          status(`Check failed: ${err.message}`, true);
        }
      });
      card.querySelector(".show").addEventListener("click", () => {
        if (monitorLayers[m.id]) {
          map.removeLayer(monitorLayers[m.id]);
          delete monitorLayers[m.id];
          return;
        }
        let layer;
        if (m.aoi_geojson) {
          layer = L.geoJSON(JSON.parse(m.aoi_geojson),
                            { style: { color: "#ffc107", weight: 2, fill: false } });
        } else {
          const bb = JSON.parse(m.bbox_json);
          layer = L.rectangle([[bb[1], bb[0]], [bb[3], bb[2]]],
                              { color: "#ffc107", weight: 2, fill: false });
        }
        layer.addTo(map);
        map.fitBounds(layer.getBounds(), { padding: [30, 30] });
        monitorLayers[m.id] = layer;
      });
      card.querySelector(".del").addEventListener("click", async () => {
        await fetch(`/monitors/${m.id}`, { method: "DELETE" });
        if (monitorLayers[m.id]) { map.removeLayer(monitorLayers[m.id]); delete monitorLayers[m.id]; }
        await refreshMonitors();
      });
      list.appendChild(card);
    }
  } catch { /* server not ready yet */ }
}

async function refreshAlerts() {
  try {
    const resp = await fetch("/monitors/alerts/feed");
    const alerts = await resp.json();
    const feed = $("alertFeed");
    if (alerts.length === 0) {
      feed.innerHTML = '<span class="hint">No alerts yet.</span>';
      return;
    }
    feed.innerHTML = alerts.slice(0, 10).map((a) => `
      <div class="alert-item sev-${a.severity}">
        <b>${a.monitor_name}</b> · ${a.scene_date} · ${a.severity.toUpperCase()}<br>
        ${a.message}
      </div>
    `).join("");
  } catch { /* ignore */ }
}

refreshMonitors();
refreshAlerts();
setInterval(() => { refreshMonitors(); refreshAlerts(); }, 60000);

// --- Analysis tools ---
function showOverlayImage(b64, bounds) {
  demActive = false; // re-enabled by loadDem after a DEM overlay loads
  const [w, s, e, n] = bounds;
  const url = `data:image/png;base64,${b64}`;
  if (imageOverlay) map.removeLayer(imageOverlay);
  imageOverlay = L.imageOverlay(url, [[s, w], [n, e]], {
    opacity: +$("opacity").value / 100,
  }).addTo(map);
  $("overlayControls").style.display = "flex";
}

function showResult(html) {
  $("analysisResult").innerHTML = html;
}

function interpretIndex(index, mean) {
  if (["ndvi", "evi", "savi"].includes(index)) {
    if (mean < 0) return "Mostly water or snow.";
    if (mean < 0.2) return "Sparse vegetation — mostly bare soil, rock, or built-up land.";
    if (mean < 0.4) return "Light vegetation — grassland, shrubs, or mixed urban green.";
    if (mean < 0.6) return "Moderate, healthy vegetation cover.";
    return "Dense, vigorous vegetation.";
  }
  if (["ndwi", "mndwi"].includes(index)) {
    return mean > 0
      ? "Area is predominantly open water."
      : "Mostly land — blue/positive patches mark water bodies.";
  }
  if (index === "nbr") {
    if (mean < 0) return "Low NBR — possible burn scar or very dry, bare ground.";
    if (mean < 0.25) return "Mixed/sparse vegetation, no strong burn signal.";
    return "Healthy unburned vegetation signature.";
  }
  return "";
}

function interpretChange(d) {
  const dir = d.mean_change < 0 ? "decline" : "improvement";
  const dom = d.pct_loss > d.pct_gain
    ? `Loss dominates (${d.pct_loss}% of area, ${d.area_loss_km2} km²).`
    : d.pct_gain > d.pct_loss
      ? `Gain dominates (${d.pct_gain}% of area, ${d.area_gain_km2} km²).`
      : "Loss and gain roughly balance.";
  return `Overall ${dir} between the two dates. ${dom}`;
}

$("indexBtn").addEventListener("click", async () => {
  const btn = $("indexBtn");
  btn.disabled = true;
  const index = $("indexSel").value;
  status(`Computing ${index.toUpperCase()} map…`);
  try {
    const resp = await fetch("/analysis/index-map", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_start: $("dateStart").value,
        date_end: $("dateEnd").value,
        index: index,
        resolution: Math.max(+$("resolution").value, 20),
        max_cloud_cover: +$("cloudMax").value,
        geometry: aoiGeometry,
        scene_id: lastLoaded ? lastLoaded.scene_id : null,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    showOverlayImage(d.image_base64, d.bounds);
    const s = d.stats;
    showResult(`
      <b>${index.toUpperCase()}</b> · ${d.date}<br>
      mean <b>${s.mean}</b> · std ${s.std}<br>
      range ${s.min} → ${s.max}<br>
      ${s.pct_positive}% positive pixels<br>
      <i>📖 ${interpretIndex(index, s.mean)}</i>
    `);
    status(`${index.toUpperCase()} map loaded (green = high, red = low).`);
  } catch (err) {
    status(`Index map failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

$("indexTifBtn").addEventListener("click", async (e) => {
  e.target.disabled = true;
  const index = $("indexSel").value;
  status(`Preparing ${index.toUpperCase()} GeoTIFF…`);
  try {
    await downloadBlob("/analysis/index-map/download", {
      bbox: currentBBox(),
      date_start: $("dateStart").value, date_end: $("dateEnd").value,
      index: index, resolution: Math.max(+$("resolution").value, 20),
      max_cloud_cover: +$("cloudMax").value, geometry: aoiGeometry,
      scene_id: lastLoaded ? lastLoaded.scene_id : null,
    }, "ecosentinel_index.tif");
    status(`${index.toUpperCase()} GeoTIFF downloaded — float32 values, NaN nodata.`);
  } catch (err) {
    status(`GeoTIFF failed: ${err.message}`, true);
  } finally { e.target.disabled = false; }
});

$("changeTifBtn").addEventListener("click", async (e) => {
  e.target.disabled = true;
  const index = $("indexSel").value;
  const idx = ["ndvi", "ndwi", "nbr"].includes(index) ? index : "ndvi";
  status(`Preparing Δ${idx.toUpperCase()} GeoTIFF…`);
  try {
    await downloadBlob("/analysis/change-map/download", {
      bbox: currentBBox(),
      date_before_start: $("beforeStart").value, date_before_end: $("beforeEnd").value,
      date_after_start: $("dateStart").value, date_after_end: $("dateEnd").value,
      index: idx, resolution: Math.max(+$("resolution").value, 20),
      max_cloud_cover: +$("cloudMax").value, geometry: aoiGeometry,
    }, "ecosentinel_change.tif");
    status("Change GeoTIFF downloaded — positive = gain, negative = loss.");
  } catch (err) {
    status(`GeoTIFF failed: ${err.message}`, true);
  } finally { e.target.disabled = false; }
});

// --- Time series (zonal stats) ---
let tsRows = [];

$("timeseriesBtn").addEventListener("click", async (e) => {
  e.target.disabled = true;
  const index = $("indexSel").value;
  status(`Computing ${index.toUpperCase()} time series — one scene per date, hang tight…`);
  try {
    const resp = await fetch("/analysis/timeseries", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_start: $("dateStart").value, date_end: $("dateEnd").value,
        index: index, resolution: 60,
        max_cloud_cover: +$("cloudMax").value, geometry: aoiGeometry,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    tsRows = d.rows;
    drawTimeseries(d.index, d.rows);
    const first = d.rows[0], last = d.rows[d.rows.length - 1];
    const trend = last.mean - first.mean;
    showResult(`
      <b>📈 ${d.index.toUpperCase()} time series</b> · ${d.n_dates} observations<br>
      ${first.date}: mean ${first.mean} → ${last.date}: mean ${last.mean}<br>
      <i>📖 Net ${trend >= 0 ? "increase" : "decrease"} of ${Math.abs(trend).toFixed(3)}
      over the period.</i>
    `);
    status(`Time series ready: ${d.n_dates} dates. CSV below the chart.`);
  } catch (err) {
    status(`Time series failed: ${err.message}`, true);
  } finally { e.target.disabled = false; }
});

function drawTimeseries(index, rows) {
  const svg = $("tsChart");
  const W = 290, H = 110, PAD = 18;
  const means = rows.map((r) => r.mean);
  const lo = Math.min(...means), hi = Math.max(...means);
  const range = hi - lo || 1;
  const x = (i) => PAD + (i / Math.max(rows.length - 1, 1)) * (W - 2 * PAD);
  const y = (v) => H - PAD - ((v - lo) / range) * (H - 2 * PAD);
  const pts = means.map((m, i) => `${x(i).toFixed(1)},${y(m).toFixed(1)}`).join(" ");
  svg.innerHTML = `
    <rect width="${W}" height="${H}" fill="#11241c" rx="6"/>
    <polyline points="${pts}" fill="none" stroke="#4caf50" stroke-width="2"/>
    ${means.map((m, i) =>
      `<circle cx="${x(i)}" cy="${y(m)}" r="2.5" fill="#a5d6a7">
         <title>${rows[i].date}: ${m}</title></circle>`).join("")}
    <text x="${PAD}" y="12" fill="#a5d6a7" font-size="9">${hi.toFixed(2)}</text>
    <text x="${PAD}" y="${H - 5}" fill="#a5d6a7" font-size="9">${lo.toFixed(2)}</text>
    <text x="${W - 70}" y="12" fill="#a5d6a7" font-size="9">${index.toUpperCase()} mean</text>
  `;
  $("tsResult").style.display = "block";
}

$("tsCsvBtn").addEventListener("click", () => {
  if (!tsRows.length) return;
  const header = Object.keys(tsRows[0]).join(",");
  const lines = tsRows.map((r) => Object.values(r).join(","));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([header + "\n" + lines.join("\n")],
                                        { type: "text/csv" }));
  a.download = `ecosentinel_${$("indexSel").value}_timeseries.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
});

$("changeBtn").addEventListener("click", async () => {
  const btn = $("changeBtn");
  btn.disabled = true;
  const index = $("indexSel").value;
  const idx = ["ndvi", "ndwi", "nbr"].includes(index) ? index : "ndvi";
  status(`Computing ${idx.toUpperCase()} change map…`);
  try {
    const resp = await fetch("/analysis/change-map", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_before_start: $("beforeStart").value,
        date_before_end: $("beforeEnd").value,
        date_after_start: $("dateStart").value,
        date_after_end: $("dateEnd").value,
        index: idx,
        resolution: Math.max(+$("resolution").value, 20),
        max_cloud_cover: +$("cloudMax").value,
        geometry: aoiGeometry,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    showOverlayImage(d.image_base64, d.bounds);
    showResult(`
      <b>Δ${idx.toUpperCase()}</b> · ${d.date_before} → ${d.date_after}<br>
      severity: <b>${d.severity.toUpperCase()}</b><br>
      mean change <b>${d.mean_change}</b><br>
      loss ${d.pct_loss}% (${d.area_loss_km2} km²)<br>
      gain ${d.pct_gain}% (${d.area_gain_km2} km²)<br>
      <i>📖 ${interpretChange(d)}</i>
    `);
    status("Change map loaded (red = loss, green = gain).");
  } catch (err) {
    status(`Change map failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

$("carbonBtn").addEventListener("click", async () => {
  const btn = $("carbonBtn");
  btn.disabled = true;
  status("Estimating carbon stocks for both periods…");
  try {
    const resp = await fetch("/analysis/carbon", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bbox: currentBBox(),
        date_before_start: $("beforeStart").value,
        date_before_end: $("beforeEnd").value,
        date_after_start: $("dateStart").value,
        date_after_end: $("dateEnd").value,
        max_cloud_cover: +$("cloudMax").value,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const d = await resp.json();
    const icon = d.trend === "sequestration" ? "📈" : "📉";
    const cars = Math.abs(Math.round(d.co2_equivalent_change_Mg / 4.6));
    showResult(`
      <b>🌳 Carbon</b> · trend: ${icon} <b>${d.trend.toUpperCase()}</b><br>
      before: ${d.total_carbon_before_Mg.toLocaleString()} Mg C<br>
      after: ${d.total_carbon_after_Mg.toLocaleString()} Mg C<br>
      net: <b>${d.net_carbon_change_Mg.toLocaleString()} Mg C</b><br>
      CO₂ equivalent: ${d.co2_equivalent_change_Mg.toLocaleString()} Mg<br>
      <i>📖 ${d.trend === "sequestration"
        ? "Vegetation gained biomass — this area absorbed carbon"
        : "Vegetation lost biomass — carbon was released"}
      ≈ the annual emissions of ${cars.toLocaleString()} cars.</i>
    `);
    status("Carbon estimate complete.");
  } catch (err) {
    status(`Carbon estimate failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

async function loadPreview(sceneId, date, btn) {
  btn.disabled = true;
  btn.textContent = "…";
  const res = +$("resolution").value;
  status(`Streaming ${date} imagery at ${res} m…`);

  try {
    const resp = await fetch("/analysis/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scene_id: sceneId,
        bbox: currentBBox(),
        resolution: res,
        geometry: aoiGeometry,
      }),
    });
    if (!resp.ok) throw new Error(await apiError(resp));
    const data = await resp.json();

    const [w, s, e, n] = data.bounds;
    const bounds = [[s, w], [n, e]];
    const url = `data:image/png;base64,${data.image_base64}`;

    if (imageOverlay) map.removeLayer(imageOverlay);
    imageOverlay = L.imageOverlay(url, bounds, {
      opacity: +$("opacity").value / 100,
    }).addTo(map);

    $("overlayControls").style.display = "flex";
    lastLoaded = { scene_id: sceneId, resolution: res };
    $("downloadBtn").style.display = "block";
    status(`Loaded ${date} · ${data.width}×${data.height} px @ ${res} m`);
  } catch (err) {
    status(`Load failed: ${err.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Load";
  }
}
