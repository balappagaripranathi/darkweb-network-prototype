(function () {
  const host = document.getElementById("graph");
  if (!host) return;

  let links = [];
  let domains = [];
  try {
    links = JSON.parse(host.dataset.links || "[]");
    domains = JSON.parse(host.dataset.domains || "[]");
  } catch (_e) {
    return;
  }

  if (!domains.length) return;

  const SVG_NS = "http://www.w3.org/2000/svg";
  function el(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    }
    if (text !== undefined) {
      node.textContent = text;
    }
    return node;
  }

  function makeBadge(domain) {
    const stem = String(domain).split(".")[0];
    const parts = stem.split(/[-_]+/).filter(Boolean);
    if (parts.length >= 2) {
      return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }
    return stem.slice(0, 2).toUpperCase() || "?";
  }

  const width = 900;
  const height = 270;
  const cx = width / 2;
  const cy = height / 2;
  const rx = domains.length === 1 ? 0 : Math.min(330, domains.length * 48 + 40);
  const ry = domains.length === 1 ? 0 : 92;

  const points = {};
  domains.forEach((d, i) => {
    const angle = (2 * Math.PI * i) / Math.max(domains.length, 1) - Math.PI / 2;
    points[d] = { x: cx + rx * Math.cos(angle), y: cy + ry * Math.sin(angle) };
  });

  // Group multiple shared identifiers between the same pair so edges do not stack invisibly.
  const pairMap = new Map();
  links.forEach((l) => {
    if (!points[l.source] || !points[l.target] || l.source === l.target) return;
    const key = [l.source, l.target].sort().join("\u0000");
    if (!pairMap.has(key)) {
      pairMap.set(key, { source: l.source, target: l.target, items: [] });
    }
    pairMap.get(key).items.push(l);
  });

  const svg = el("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "Website relationship graph",
  });

  // Draw edges first so nodes sit cleanly on top.
  pairMap.forEach((edge) => {
    const a = points[edge.source];
    const b = points[edge.target];
    const strokeWidth = Math.min(5, 1.8 + (edge.items.length - 1) * 0.9);
    const summary = edge.items
      .map((item) => (item.detail ? `${item.label}: ${item.detail}` : item.label))
      .join(" | ");

    const group = el("g", {});
    group.appendChild(el("title", {}, `${edge.source} ↔ ${edge.target}: ${summary}`));
    group.appendChild(
      el("line", {
        x1: a.x,
        y1: a.y,
        x2: b.x,
        y2: b.y,
        stroke: "#648bc6",
        "stroke-width": strokeWidth,
        opacity: "0.8",
      })
    );

    const mx = (a.x + b.x) / 2;
    const my = (a.y + b.y) / 2;
    const labelText = edge.items.length === 1 ? edge.items[0].label : `${edge.items.length} links`;
    const pillWidth = Math.max(46, labelText.length * 6.2 + 12);
    group.appendChild(
      el("rect", {
        x: mx - pillWidth / 2,
        y: my - 9,
        width: pillWidth,
        height: 18,
        rx: 9,
        fill: "#121f38",
        stroke: "#486b9e",
        "stroke-width": 1,
      })
    );
    group.appendChild(
      el(
        "text",
        {
          x: mx,
          y: my + 3.5,
          "text-anchor": "middle",
          fill: "#cfe0ff",
          "font-size": 10,
          "font-weight": 600,
        },
        labelText
      )
    );
    svg.appendChild(group);
  });

  Object.entries(points).forEach(([name, p]) => {
    const group = el("g", {});
    group.appendChild(el("title", {}, name));
    group.appendChild(
      el("circle", {
        cx: p.x,
        cy: p.y,
        r: 21,
        fill: "#315d9c",
        stroke: "#9fc5ff",
        "stroke-width": 2,
      })
    );
    group.appendChild(
      el(
        "text",
        {
          x: p.x,
          y: p.y + 4,
          "text-anchor": "middle",
          fill: "#ffffff",
          "font-size": 11,
          "font-weight": 700,
        },
        makeBadge(name)
      )
    );
    group.appendChild(
      el(
        "text",
        {
          x: p.x,
          y: p.y + 39,
          "text-anchor": "middle",
          fill: "#c6d5ee",
          "font-size": 11,
        },
        name.slice(0, 24)
      )
    );
    svg.appendChild(group);
  });

  host.replaceChildren(svg);
})();
