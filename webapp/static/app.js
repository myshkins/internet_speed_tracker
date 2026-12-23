const SVG_NS = "http://www.w3.org/2000/svg";

const state = {
  range: "24h",
  loading: false,
};

const THROUGHPUT_SERIES = [
  { key: "download_mbps", label: "Download", cls: "down", unit: "Mbps" },
  { key: "upload_mbps", label: "Upload", cls: "up", unit: "Mbps" },
];

const LATENCY_SERIES = [
  { key: "latency_ms", label: "Ping", cls: "latency", unit: "ms" },
  { key: "jitter_ms", label: "Jitter", cls: "jitter", unit: "ms" },
];

function el(name, attrs = {}) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) {
    node.setAttribute(key, String(value));
  }
  return node;
}

function isNum(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function fmtMbps(value) {
  if (!isNum(value)) return "—";
  if (value >= 100) return value.toFixed(0);
  if (value >= 10) return value.toFixed(1);
  return value.toFixed(2);
}

function fmtMs(value) {
  if (!isNum(value)) return "—";
  return value >= 10 ? value.toFixed(0) : value.toFixed(1);
}

function fmtTime(ts) {
  return new Date(ts).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtClock(ts) {
  return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function fmtTick(ts, spanMs) {
  const date = new Date(ts);
  if (spanMs <= 36 * 3600 * 1000) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  if (spanMs <= 14 * 86400 * 1000) {
    return date.toLocaleString([], { weekday: "short", hour: "2-digit" });
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function showEmpty(svg, width, height, message) {
  const note = el("text", {
    x: width / 2,
    y: height / 2,
    class: "empty-note",
  });
  note.textContent = message;
  svg.appendChild(note);
}

function seriesPath(points, key, xScale, yScale) {
  let d = "";
  let drawing = false;
  for (const point of points) {
    const value = point[key];
    if (!isNum(value)) {
      drawing = false;
      continue;
    }
    const x = xScale(new Date(point.ts).getTime());
    const y = yScale(value);
    d += `${drawing ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`;
    drawing = true;
  }
  return d;
}

function renderChart(svg, tip, points, series, options = {}) {
  const width = svg.viewBox.baseVal.width;
  const height = svg.viewBox.baseVal.height;
  while (svg.firstChild) svg.removeChild(svg.firstChild);
  tip.classList.add("hidden");

  const margin = { top: 12, right: 18, bottom: 30, left: 52 };
  const innerWidth = width - margin.left - margin.right;
  const innerHeight = height - margin.top - margin.bottom;

  const sorted = points
    .filter((p) => p && p.ts)
    .slice()
    .sort((a, b) => new Date(a.ts) - new Date(b.ts));

  if (sorted.length === 0) {
    showEmpty(svg, width, height, "No measurements in this range yet.");
    return;
  }

  const times = sorted.map((p) => new Date(p.ts).getTime());
  let xMin = times[0];
  let xMax = times[times.length - 1];
  if (xMax === xMin) {
    xMin -= 30 * 60 * 1000;
    xMax += 30 * 60 * 1000;
  }

  const values = [];
  for (const s of series) {
    for (const p of sorted) {
      if (isNum(p[s.key])) values.push(p[s.key]);
    }
  }
  if (values.length === 0) {
    showEmpty(svg, width, height, `No ${options.emptyLabel || "data"} in this range.`);
    return;
  }

  let yMax = Math.max(...values);
  if (yMax <= 0) yMax = 1;
  yMax *= options.headroom || 1.15;
  if (options.minCeil && yMax < options.minCeil) yMax = options.minCeil;

  const xScale = (t) => margin.left + ((t - xMin) / (xMax - xMin)) * innerWidth;
  const yScale = (v) => margin.top + innerHeight - (v / yMax) * innerHeight;

  const gridCount = 4;
  for (let i = 0; i <= gridCount; i += 1) {
    const value = (yMax / gridCount) * i;
    const y = yScale(value);
    svg.appendChild(
      el("line", {
        class: "grid-line",
        x1: margin.left,
        y1: y,
        x2: margin.left + innerWidth,
        y2: y,
      })
    );
    const label = el("text", {
      x: margin.left - 8,
      y: y + 4,
      "text-anchor": "end",
    });
    label.textContent = options.formatValue
      ? options.formatValue(value)
      : value.toFixed(0);
    svg.appendChild(label);
  }

  const spanMs = xMax - xMin;
  const xTicks = 5;
  for (let i = 0; i <= xTicks; i += 1) {
    const t = xMin + (spanMs / xTicks) * i;
    const x = xScale(t);
    const label = el("text", {
      x,
      y: height - 8,
      "text-anchor": i === 0 ? "start" : i === xTicks ? "end" : "middle",
    });
    label.textContent = fmtTick(t, spanMs);
    svg.appendChild(label);
  }

  svg.appendChild(
    el("line", {
      class: "axis-line",
      x1: margin.left,
      y1: margin.top + innerHeight,
      x2: margin.left + innerWidth,
      y2: margin.top + innerHeight,
    })
  );

  for (const s of series) {
    const d = seriesPath(sorted, s.key, xScale, yScale);
    if (!d) continue;
    svg.appendChild(el("path", { class: `line ${s.cls}`, d }));
    if (sorted.length <= 120) {
      for (const p of sorted) {
        if (!isNum(p[s.key])) continue;
        svg.appendChild(
          el("circle", {
            class: `dot ${s.cls}`,
            cx: xScale(new Date(p.ts).getTime()),
            cy: yScale(p[s.key]),
            r: 2.5,
          })
        );
      }
    }
  }

  const crosshair = el("line", {
    class: "crosshair",
    x1: 0,
    y1: margin.top,
    x2: 0,
    y2: margin.top + innerHeight,
  });
  crosshair.style.visibility = "hidden";
  svg.appendChild(crosshair);

  const overlay = el("rect", {
    x: margin.left,
    y: margin.top,
    width: innerWidth,
    height: innerHeight,
    fill: "transparent",
  });
  svg.appendChild(overlay);

  overlay.addEventListener("mousemove", (event) => {
    const box = svg.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * width;
    const t = xMin + ((px - margin.left) / innerWidth) * spanMs;
    let nearest = sorted[0];
    let best = Infinity;
    for (const p of sorted) {
      const dt = Math.abs(new Date(p.ts).getTime() - t);
      if (dt < best) {
        best = dt;
        nearest = p;
      }
    }
    const nx = xScale(new Date(nearest.ts).getTime());
    crosshair.setAttribute("x1", nx);
    crosshair.setAttribute("x2", nx);
    crosshair.style.visibility = "visible";

    tip.innerHTML = "";
    const head = document.createElement("div");
    head.className = "tip-time";
    head.textContent = fmtTime(nearest.ts);
    tip.appendChild(head);
    for (const s of series) {
      const value = nearest[s.key];
      if (!isNum(value)) continue;
      const row = document.createElement("div");
      row.className = "tip-row";
      const swatch = document.createElement("i");
      swatch.className = `swatch ${s.cls}`;
      const text = document.createElement("span");
      text.textContent = `${s.label}: ${s.unit === "ms" ? fmtMs(value) : fmtMbps(value)} ${s.unit}`;
      row.appendChild(swatch);
      row.appendChild(text);
      tip.appendChild(row);
    }
    if (nearest.samples && nearest.samples > 1) {
      const row = document.createElement("div");
      row.className = "tip-time";
      row.textContent = `avg of ${nearest.samples} samples`;
      tip.appendChild(row);
    }

    tip.classList.remove("hidden");
    const boxWidth = box.width;
    const tipWidth = tip.offsetWidth;
    let left = (nx / width) * boxWidth + 14;
    if (left + tipWidth > boxWidth) left = (nx / width) * boxWidth - tipWidth - 14;
    const top = Math.max(0, (yScale(0) / height) * box.height - tip.offsetHeight - 8);
    tip.style.left = `${Math.max(0, left)}px`;
    tip.style.top = `${Math.max(0, Math.min(top, box.height - tip.offsetHeight))}px`;
  });

  overlay.addEventListener("mouseleave", () => {
    crosshair.style.visibility = "hidden";
    tip.classList.add("hidden");
  });
}

function renderMeta(meta) {
  const last = meta.last_ok;
  document.getElementById("stat-last").textContent = last ? fmtTime(last.ts) : "—";
  document.getElementById("stat-down").textContent = last
    ? `${fmtMbps(last.download_mbps)} Mbps`
    : "—";
  document.getElementById("stat-up").textContent = last
    ? `${fmtMbps(last.upload_mbps)} Mbps`
    : "—";
  document.getElementById("stat-latency").textContent = last
    ? `${fmtMs(last.latency_ms)} ms`
    : "—";
  document.getElementById("stat-count").textContent = String(meta.total_samples ?? 0);

  const banner = document.getElementById("failure-banner");
  const failure = meta.last_failure;
  if (failure && (!last || failure.ts > last.ts)) {
    banner.textContent = `Latest test failed at ${fmtTime(failure.ts)}: ${failure.error || "unknown error"}`;
    banner.classList.remove("hidden");
  } else {
    banner.classList.add("hidden");
  }

  const dbRange = document.getElementById("db-range");
  dbRange.textContent = meta.first_ts
    ? `History since ${fmtTime(meta.first_ts)}`
    : "No history yet";
}

function setUpdated(text) {
  document.getElementById("updated").textContent = text;
}

async function load() {
  if (state.loading) return;
  state.loading = true;
  try {
    const response = await fetch(`/api/measurements?range=${encodeURIComponent(state.range)}`, {
      cache: "no-store",
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    renderMeta(data.meta);
    renderChart(
      document.getElementById("throughput"),
      document.getElementById("throughput-tip"),
      data.points,
      THROUGHPUT_SERIES,
      {
        formatValue: (v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1)),
        emptyLabel: "throughput",
        minCeil: 1,
      }
    );
    renderChart(
      document.getElementById("latency"),
      document.getElementById("latency-tip"),
      data.points,
      LATENCY_SERIES,
      {
        formatValue: (v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1)),
        emptyLabel: "latency",
      }
    );
    setUpdated(`Updated ${new Date().toLocaleTimeString()}`);
  } catch (error) {
    setUpdated(`Update failed: ${error.message}`);
  } finally {
    state.loading = false;
  }
}

function bindControls() {
  const ranges = document.getElementById("ranges");
  ranges.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-range]");
    if (!button) return;
    state.range = button.dataset.range;
    for (const b of ranges.querySelectorAll("button")) {
      b.classList.toggle("active", b === button);
    }
    load();
  });

  document.getElementById("refresh").addEventListener("click", load);
}

bindControls();
load();
setInterval(load, 60_000);
