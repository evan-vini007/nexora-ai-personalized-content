/* =========================================================
   NEXORA VISUALS
   ---------------------------------------------------------
   Draws the visual explanation formats of backend/visuals.py as SVG
   with real text labels (readable, selectable, offered as text too):

     hierarchy    parent box over its children, generalisation arrows
     pipeline     inputs -> numbered process -> outputs
     timeline     a Gantt chart on a numbered time axis
     table_split  one table split into smaller tables (shared columns marked)
     memory       stacked memory regions
     layers       system layers from the user down
     comparison   two columns, and what both share
     cycle        steps on a circle, each leading to the next
     journey      stages, actions and how the user feels
     key_ideas    the answer's own key ideas around its topic

   Flowcharts and concept maps stay with nexora-diagram.js.
   render(visual) -> {svg, width, height, text, name}
   ========================================================= */

const NexoraVisual = (() => {

    const NS = "http://www.w3.org/2000/svg";
    const W = 760;
    const FONT = 14;
    const LINE = 18;
    const CHAR = 7.4;                 // average width of a 14px character

    const NAMES = {
        hierarchy: "Hierarchy", pipeline: "Input → process → output", timeline: "Timeline",
        table_split: "Table decomposition", memory: "Memory layout", layers: "Layers",
        comparison: "Comparison", cycle: "Cycle", journey: "User journey", key_ideas: "Key ideas"
    };

    function el(name, attributes = {}, parent = null, text = null) {
        const node = document.createElementNS(NS, name);
        Object.entries(attributes).forEach(([k, v]) => node.setAttribute(k, v));
        if (text !== null) {
            node.textContent = text;
        }
        if (parent) {
            parent.appendChild(node);
        }
        return node;
    }

    // Words wrapped into lines no wider than width px.
    function wrap(text, width, size = FONT) {
        const per = Math.max(6, Math.floor(width / (CHAR * size / FONT)));
        const lines = [];
        let line = "";
        String(text || "").split(/\s+/).forEach(word => {
            if (!word) {
                return;
            }
            if ((line + " " + word).trim().length > per && line) {
                lines.push(line);
                line = word;
            }
            else {
                line = (line + " " + word).trim();
            }
        });
        if (line) {
            lines.push(line);
        }
        return lines.length ? lines : [""];
    }

    function textBlock(parent, lines, x, y, { size = FONT, weight = 400, anchor = "middle", cls = "vz-text" } = {}) {
        const t = el("text", { x, y, "text-anchor": anchor, class: cls, "font-size": size, "font-weight": weight }, parent);
        lines.forEach((line, i) => el("tspan", { x, dy: i === 0 ? 0 : size * 1.3 }, t, line));
        return lines.length * size * 1.3;
    }

    function box(parent, x, y, w, h, cls, rx = 12) {
        return el("rect", { x, y, width: w, height: h, rx, class: cls }, parent);
    }

    function arrow(parent, x1, y1, x2, y2, cls = "vz-arrow", marker = "vz-head") {
        return el("line", { x1, y1, x2, y2, class: cls, "marker-end": `url(#${marker})` }, parent);
    }

    function defs(svg) {
        const d = el("defs", {}, svg);
        const head = el("marker", { id: "vz-head", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 8,
                                    markerHeight: 8, orient: "auto-start-reverse" }, d);
        el("path", { d: "M0 0 L10 5 L0 10 z", class: "vz-arrowhead" }, head);
        const tri = el("marker", { id: "vz-tri", viewBox: "0 0 12 12", refX: 11, refY: 6, markerWidth: 12,
                                   markerHeight: 12, orient: "auto" }, d);
        el("path", { d: "M0 0 L12 6 L0 12 z", class: "vz-triangle" }, tri);
    }

    // A box with a title and a list of members; returns its height.
    function card(parent, x, y, w, title, items, cls = "vz-card") {
        const titleLines = wrap(title, w - 24);
        const itemLines = items.map(i => wrap(i, w - 34, 13));
        const h = 16 + titleLines.length * 18 + (items.length ? 10 + itemLines.reduce((n, l) => n + l.length * 17 + 4, 0) : 0) + 10;
        const g = el("g", { class: cls }, parent);
        box(g, x, y, w, h, "vz-box");
        textBlock(g, titleLines, x + w / 2, y + 26, { weight: 700, cls: "vz-title" });
        let cy = y + 22 + titleLines.length * 18 + 8;
        if (items.length) {
            el("line", { x1: x + 12, y1: cy - 6, x2: x + w - 12, y2: cy - 6, class: "vz-rule" }, g);
        }
        itemLines.forEach(lines => {
            el("circle", { cx: x + 18, cy: cy + 6, r: 3, class: "vz-dot" }, g);
            textBlock(g, lines, x + 28, cy + 11, { size: 13, anchor: "start" });
            cy += lines.length * 17 + 4;
        });
        return h;
    }

    function pill(parent, x, y, w, text, cls = "vz-pill") {
        const lines = wrap(text, w - 20, 13);
        const h = 16 + lines.length * 17;
        const g = el("g", { class: cls }, parent);
        box(g, x, y, w, h, "vz-box", h / 2 > 18 ? 14 : h / 2);
        textBlock(g, lines, x + w / 2, y + 22, { size: 13 });
        return h;
    }


    /* ================= FORMATS ================= */

    const draw = {

        hierarchy(svg, v) {
            const parentW = 300;
            const ph = card(svg, (W - parentW) / 2, 20, parentW, v.parent.name, v.parent.members, "vz-card vz-root");
            const n = v.children.length;
            const gap = 16;
            const cw = Math.min(230, (W - 40 - gap * (n - 1)) / n);
            const total = n * cw + (n - 1) * gap;
            const top = 20 + ph + 70;
            let maxH = 0;
            v.children.forEach((child, i) => {
                const x = (W - total) / 2 + i * (cw + gap);
                const h = card(svg, x, top, cw, child.name, child.members);
                maxH = Math.max(maxH, h);
                el("path", { d: `M${x + cw / 2} ${top} V${top - 30} H${W / 2} V${20 + ph + 2}`, class: "vz-arrow",
                             "marker-end": "url(#vz-tri)" }, svg);
            });
            return top + maxH + 20;
        },

        pipeline(svg, v) {
            const col = 200, gap = 80;
            const xs = [20, 20 + col + gap, 20 + 2 * (col + gap)];
            const label = (x, text) => textBlock(svg, [text], x + col / 2, 28, { size: 12, weight: 700, cls: "vz-caption" });
            label(xs[0], "INPUT");
            label(xs[1], "PROCESS");
            label(xs[2], "OUTPUT");
            let y = 44;
            v.inputs.forEach(item => { y += pill(svg, xs[0], y, col, item, "vz-pill vz-in") + 10; });
            const inputsH = y;
            const steps = v.steps.map((s, i) => `${i + 1}. ${s}`);
            const ph = card(svg, xs[1], 44, col, "Steps", steps, "vz-card vz-process");
            y = 44;
            v.outputs.forEach(item => { y += pill(svg, xs[2], y, col, item, "vz-pill vz-out") + 10; });
            const mid = 44 + ph / 2;
            if (v.inputs.length) {
                arrow(svg, xs[0] + col + 6, mid, xs[1] - 8, mid);
            }
            if (v.outputs.length) {
                arrow(svg, xs[1] + col + 6, mid, xs[2] - 8, mid);
            }
            return Math.max(inputsH, 44 + ph, y) + 20;
        },

        timeline(svg, v) {
            const left = 150, right = W - 30, top = 30, rowH = 34;
            const min = Math.min(...v.rows.map(r => r.start));
            const max = Math.max(...v.rows.map(r => r.end));
            const scale = x => left + (x - min) / (max - min || 1) * (right - left);
            v.rows.forEach((row, i) => {
                const y = top + i * rowH;
                textBlock(svg, wrap(row.label, left - 20, 13).slice(0, 1), left - 12, y + 21, { size: 13, anchor: "end" });
                const x1 = scale(row.start), x2 = scale(row.end);
                box(svg, x1, y + 6, Math.max(4, x2 - x1), rowH - 12, `vz-bar vz-bar-${i % 4}`, 6);
                if (x2 - x1 > 44) {
                    textBlock(svg, [`${row.start}–${row.end}`], (x1 + x2) / 2, y + 22, { size: 11, cls: "vz-on-bar" });
                }
            });
            const axisY = top + v.rows.length * rowH + 8;
            el("line", { x1: left, y1: axisY, x2: right, y2: axisY, class: "vz-axis" }, svg);
            const ticks = [...new Set(v.rows.flatMap(r => [r.start, r.end]))].sort((a, b) => a - b);
            ticks.forEach(t => {
                el("line", { x1: scale(t), y1: axisY, x2: scale(t), y2: axisY + 6, class: "vz-axis" }, svg);
                textBlock(svg, [String(t)], scale(t), axisY + 20, { size: 11, cls: "vz-caption" });
            });
            if (v.unit) {
                textBlock(svg, [`time (${v.unit})`], right, axisY + 38, { size: 11, anchor: "end", cls: "vz-caption" });
            }
            return axisY + 48;
        },

        table_split(svg, v) {
            const tw = 230;
            const shared = new Set();
            const counts = {};
            v.after.forEach(t => t.columns.forEach(c => { counts[c.toLowerCase()] = (counts[c.toLowerCase()] || 0) + 1; }));
            Object.entries(counts).forEach(([c, n]) => { if (n > 1) shared.add(c); });
            const table = (x, y, t) => {
                const g = el("g", { class: "vz-table" }, svg);
                const h = 34 + t.columns.length * 26;
                box(g, x, y, tw, h, "vz-box", 10);
                box(g, x, y, tw, 34, "vz-table-head", 10);
                textBlock(g, wrap(t.name, tw - 20).slice(0, 1), x + tw / 2, y + 22, { weight: 700, cls: "vz-on-dark" });
                t.columns.forEach((c, i) => {
                    const cy = y + 34 + i * 26;
                    if (i) {
                        el("line", { x1: x, y1: cy, x2: x + tw, y2: cy, class: "vz-rule" }, g);
                    }
                    textBlock(g, [c], x + 14, cy + 18, { size: 13, anchor: "start",
                        cls: shared.has(c.toLowerCase()) ? "vz-key" : "vz-text" });
                });
                return h;
            };
            const bh = table(20, 30, v.before);
            let y = 30, maxRight = 0;
            v.after.forEach(t => {
                const h = table(W - tw - 20, y, t);
                arrow(svg, 20 + tw + 8, 30 + bh / 2, W - tw - 28, y + h / 2);
                y += h + 18;
                maxRight = y;
            });
            if (shared.size) {
                textBlock(svg, ["Highlighted: columns that link the tables"], 20, Math.max(30 + bh, maxRight) + 16,
                          { size: 12, anchor: "start", cls: "vz-caption" });
            }
            return Math.max(30 + bh, maxRight) + 30;
        },

        memory(svg, v) {
            const x = 140, w = W - 280;
            let y = 20;
            v.regions.forEach((region, i) => {
                const lines = region.items.map(it => wrap(it, w - 40, 13));
                const h = Math.max(54, 34 + lines.reduce((n, l) => n + l.length * 17 + 2, 0));
                box(svg, x, y, w, h, `vz-region vz-region-${i % 4}`, 4);
                textBlock(svg, [region.name], x - 14, y + h / 2 + 5, { weight: 700, anchor: "end", cls: "vz-title" });
                let cy = y + 24;
                lines.forEach(l => { textBlock(svg, l, x + w / 2, cy, { size: 13 }); cy += l.length * 17 + 2; });
                y += h;
            });
            return y + 20;
        },

        layers(svg, v) {
            const x = 60, w = W - 120;
            let y = 20;
            v.layers.forEach((layer, i) => {
                const detail = layer.detail ? wrap(layer.detail, w - 40, 13) : [];
                const h = 40 + detail.length * 17;
                box(svg, x, y, w, h, `vz-layer vz-layer-${i % 4}`, 12);
                textBlock(svg, [layer.name], x + w / 2, y + 24, { weight: 700, cls: "vz-title" });
                if (detail.length) {
                    textBlock(svg, detail, x + w / 2, y + 44, { size: 13 });
                }
                y += h;
                if (i < v.layers.length - 1) {
                    el("line", { x1: W / 2, y1: y + 2, x2: W / 2, y2: y + 20, class: "vz-arrow", "marker-end": "url(#vz-head)",
                                 "marker-start": "url(#vz-head)" }, svg);
                    y += 22;
                }
            });
            return y + 20;
        },

        comparison(svg, v) {
            const cw = (W - 60) / 2;
            const lh = card(svg, 20, 20, cw, v.left.name, v.left.points, "vz-card vz-left");
            const rh = card(svg, 40 + cw, 20, cw, v.right.name, v.right.points, "vz-card vz-right");
            let y = 20 + Math.max(lh, rh);
            if (v.shared.length) {
                y += 20;
                y += card(svg, W / 4, y, W / 2, "Both", v.shared, "vz-card vz-shared");
            }
            return y + 20;
        },

        cycle(svg, v) {
            const n = v.steps.length;
            const r = Math.min(200, 70 + n * 18);
            const cx = W / 2, cy = r + 70;
            const pos = v.steps.map((_, i) => {
                const a = -Math.PI / 2 + i * 2 * Math.PI / n;
                return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
            });
            pos.forEach(([x1, y1], i) => {
                const [x2, y2] = pos[(i + 1) % n];
                const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
                const ox = (mx - cx) * 0.25, oy = (my - cy) * 0.25;
                el("path", { d: `M${x1} ${y1} Q${mx + ox} ${my + oy} ${x2} ${y2}`, class: "vz-arrow vz-cycle-arc",
                             "marker-end": "url(#vz-head)" }, svg);
            });
            pos.forEach(([x, y], i) => {
                const lines = wrap(v.steps[i], 140, 13);
                const h = 22 + lines.length * 17;
                box(svg, x - 80, y - h / 2, 160, h, "vz-box vz-step", 14);
                textBlock(svg, lines, x, y - h / 2 + 18 + 4, { size: 13 });
                el("circle", { cx: x - 80, cy: y - h / 2, r: 11, class: "vz-num" }, svg);
                textBlock(svg, [String(i + 1)], x - 80, y - h / 2 + 4, { size: 11, weight: 700, cls: "vz-on-dark" });
            });
            return cy + r + 70;
        },

        journey(svg, v) {
            const n = v.stages.length;
            // the outer stages sit far enough in for their centred labels to fit
            const pad = n > 1 ? Math.min(85, 10 + (W - 20) / (2 * n)) : W / 2;
            const step = n > 1 ? (W - 2 * pad) / (n - 1) : 0;
            const level = { positive: 50, neutral: 90, negative: 130 };
            const points = v.stages.map((s, i) => [pad + i * step, level[s.feeling] || 90]);
            textBlock(svg, ["feels good"], 8, 54, { size: 11, anchor: "start", cls: "vz-caption" });
            textBlock(svg, ["feels bad"], 8, 134, { size: 11, anchor: "start", cls: "vz-caption" });
            el("polyline", { points: points.map(p => p.join(",")).join(" "), class: "vz-emotion" }, svg);
            let maxH = 0;
            v.stages.forEach((stage, i) => {
                const [x, y] = points[i];
                el("circle", { cx: x, cy: y, r: 8, class: `vz-feel vz-feel-${stage.feeling}` }, svg);
                const w = Math.min(150, 2 * pad - 20, n > 1 ? step - 8 : 150);
                const name = wrap(stage.name, w, 13);
                const action = stage.action ? wrap(stage.action, w, 12) : [];
                textBlock(svg, name, x, 180, { size: 13, weight: 700, cls: "vz-title" });
                textBlock(svg, action, x, 186 + name.length * 17, { size: 12 });
                maxH = Math.max(maxH, 186 + name.length * 17 + action.length * 16);
            });
            return maxH + 20;
        },

        key_ideas(svg, v) {
            const ch = pill(svg, W / 2 - 150, 20, 300, v.center, "vz-pill vz-center");
            const cols = 2, cw = (W - 60) / cols;
            let y = 20 + ch + 30;
            for (let i = 0; i < v.ideas.length; i += cols) {
                let rowH = 0;
                for (let j = 0; j < cols && i + j < v.ideas.length; j++) {
                    const x = 20 + j * (cw + 20);
                    const h = pill(svg, x, y, cw, v.ideas[i + j], "vz-pill vz-idea");
                    el("line", { x1: x + cw / 2, y1: y, x2: W / 2, y2: 20 + ch, class: "vz-link" }, svg);
                    rowH = Math.max(rowH, h);
                }
                y += rowH + 16;
            }
            return y + 10;
        }
    };


    /* ================= TEXT VERSION ================= */

    function li(text, parent) {
        const item = document.createElement("li");
        item.textContent = text;
        parent.appendChild(item);
        return item;
    }

    function textVersion(kind, v) {
        const list = document.createElement("ul");
        list.className = "diagram-text-list";
        const group = (title, items) => {
            const item = li(title, list);
            if (items && items.length) {
                const sub = document.createElement("ul");
                items.forEach(x => li(x, sub));
                item.appendChild(sub);
            }
        };
        if (kind === "hierarchy") {
            group(`${v.parent.name} (general)`, v.parent.members);
            v.children.forEach(c => group(`${c.name} (comes from ${v.parent.name})`, c.members));
        }
        else if (kind === "pipeline") {
            group("Input", v.inputs);
            group("Process", v.steps.map((s, i) => `${i + 1}. ${s}`));
            group("Output", v.outputs);
        }
        else if (kind === "timeline") {
            v.rows.forEach(r => li(`${r.label}: ${r.start} to ${r.end}${v.unit ? ` ${v.unit}` : ""}`, list));
        }
        else if (kind === "table_split") {
            group(`Before: ${v.before.name}`, v.before.columns);
            v.after.forEach(t => group(`After: ${t.name}`, t.columns));
        }
        else if (kind === "memory") {
            v.regions.forEach(r => group(r.name, r.items));
        }
        else if (kind === "layers") {
            v.layers.forEach(l => li(l.detail ? `${l.name}: ${l.detail}` : l.name, list));
        }
        else if (kind === "comparison") {
            group(v.left.name, v.left.points);
            group(v.right.name, v.right.points);
            if (v.shared.length) {
                group("Both", v.shared);
            }
        }
        else if (kind === "cycle") {
            v.steps.forEach((s, i) => li(`${i + 1}. ${s}${i === v.steps.length - 1 ? " (then back to 1)" : ""}`, list));
        }
        else if (kind === "journey") {
            v.stages.forEach(s => li(`${s.name}${s.action ? `: ${s.action}` : ""} (${s.feeling})`, list));
        }
        else if (kind === "key_ideas") {
            group(v.center, v.ideas);
        }
        return list;
    }


    /* ================= ENTRY ================= */

    function render(raw) {
        const kind = raw.kind;
        if (!draw[kind] || !raw.visual) {
            return null;
        }
        const svg = el("svg", { class: `vz-svg vz-${kind}`, role: "img" });
        el("title", {}, svg, `${NAMES[kind]}: ${raw.title || ""}. The same content is listed as text below.`);
        defs(svg);
        const height = Math.ceil(draw[kind](svg, raw.visual));
        svg.setAttribute("viewBox", `0 0 ${W} ${height}`);
        return { svg, width: W, height, text: textVersion(kind, raw.visual), name: NAMES[kind] };
    }

    return { render, names: NAMES };

})();
