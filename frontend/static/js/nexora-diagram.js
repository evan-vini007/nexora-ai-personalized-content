/* =========================================================
   NEXORA — DIAGRAMS (Visual explanation style)
   ---------------------------------------------------------
   Draws the diagram the backend built from one learning level's
   answer (backend/diagram.py) as an SVG, with no external library:

     - layered layout: flowcharts top to bottom, wide concept maps
       left to right; boxes in each layer ordered to reduce crossings
     - loops and long jumps are routed beside the boxes, never
       through them
     - shapes carry the meaning, not colour alone: Start/End pill,
       step rectangle, decision diamond, input/output parallelogram,
       concept rounded box (main idea dark)
     - zoom out / fit / zoom in / focus (full screen), native
       scrolling for large diagrams, and a text version of every
       diagram for screen readers and printing

   NexoraDiagram.show(data)   data = the level's view (renderResults)
   NexoraDiagram.pending(visual)  the answer is being written (visual: the
                              Visual style, whose diagram follows by itself)
   ========================================================= */

const NexoraDiagram = (() => {

    const SVG_NS = "http://www.w3.org/2000/svg";

    const FONT_SIZE = 14;
    const LINE_HEIGHT = 18;
    const MAX_TEXT_WIDTH = 176;
    const PAD_X = 18;
    const PAD_Y = 12;
    const MIN_WIDTH = 112;
    const LAYER_GAP = 56;          // between layers (room for arrows and labels)
    const NODE_GAP = 28;           // between boxes of one layer
    const CHANNEL_GAP = 22;        // side lanes for loops and long jumps
    const MARGIN = 24;
    const ZOOM_STEP = 1.25;
    const MIN_ZOOM = 0.3;
    const MAX_ZOOM = 2.5;
    const TYPES = ["start", "end", "process", "decision", "input", "output", "concept"];

    const TYPE_NAMES = {
        start: "Start or end",
        process: "Step",
        decision: "Decision (yes / no)",
        input: "Input or output",
        concept: "Idea"
    };

    const $ = id => document.getElementById(id);

    const view = {
        diagram: null,
        layout: null,
        zoom: 1,
        userZoomed: false,
        focus: false,
        returnFocus: null
    };

    /* ================= TEXT ================= */

    let measureContext = null;

    function textWidth(text, weight) {
        if (!measureContext) {
            measureContext = document.createElement("canvas").getContext("2d");
        }
        const family = getComputedStyle(document.body).fontFamily || "sans-serif";
        measureContext.font = `${weight} ${FONT_SIZE}px ${family}`;
        return measureContext.measureText(text).width;
    }

    // Words wrapped to lines no wider than maxWidth (a long word is
    // kept whole on its own line).
    function wrap(label, maxWidth, weight) {
        const lines = [];
        let line = "";
        String(label).split(/\s+/).filter(Boolean).forEach(word => {
            const candidate = line ? `${line} ${word}` : word;
            if (line && textWidth(candidate, weight) > maxWidth) {
                lines.push(line);
                line = word;
            }
            else {
                line = candidate;
            }
        });
        if (line) {
            lines.push(line);
        }
        return lines.length ? lines : [""];
    }

    /* ================= DATA ================= */

    // The diagram cleaned once more on the client: anything malformed is
    // left out rather than allowed to break the page.
    function sanitize(diagram) {

        if (!diagram || diagram.available !== true || !Array.isArray(diagram.nodes)) {
            return null;
        }

        const nodes = [];
        const byId = new Map();
        diagram.nodes.forEach(n => {
            if (!n || typeof n !== "object") {
                return;
            }
            const id = String(n.id ?? "").trim();
            const label = String(n.label ?? "").trim();
            if (!id || !label || byId.has(id)) {
                return;
            }
            const node = { id, label, type: TYPES.includes(n.type) ? n.type : "process" };
            byId.set(id, node);
            nodes.push(node);
        });

        const seen = new Set();
        const edges = (Array.isArray(diagram.edges) ? diagram.edges : []).filter(e => {
            if (!e || !byId.has(String(e.source)) || !byId.has(String(e.target)) || e.source === e.target) {
                return false;
            }
            const key = `${e.source}\u0000${e.target}`;
            if (seen.has(key)) {
                return false;
            }
            seen.add(key);
            return true;
        }).map(e => ({ source: String(e.source), target: String(e.target), label: String(e.label || "") }));

        if (nodes.length < 2 || !edges.length) {
            return null;
        }

        return { kind: diagram.kind === "concept" ? "concept" : "flowchart", nodes, edges, byId };

    }

    /* ================= LAYOUT ================= */

    // Forward edges form a DAG; back edges (loops) are found by a
    // depth-first search from the entry points.
    function splitBackEdges(graph) {

        const out = new Map(graph.nodes.map(n => [n.id, []]));
        graph.edges.forEach(e => out.get(e.source).push(e));

        const incoming = new Set(graph.edges.map(e => e.target));
        const roots = graph.nodes.filter(n => n.type === "start" || !incoming.has(n.id));
        const order = roots.length ? roots : [graph.nodes[0]];

        const stateOf = new Map();          // 1 = on the stack, 2 = done
        // An edge the diagram calls a repetition always goes back.
        const back = new Set(graph.edges.filter(e => /^(repeat|loop|again)$/i.test(e.label)));

        const visit = id => {
            stateOf.set(id, 1);
            out.get(id).forEach(e => {
                if (back.has(e)) return;
                const s = stateOf.get(e.target);
                if (s === 1) {
                    back.add(e);
                }
                else if (!s) {
                    visit(e.target);
                }
            });
            stateOf.set(id, 2);
        };

        order.forEach(n => { if (!stateOf.get(n.id)) visit(n.id); });
        graph.nodes.forEach(n => { if (!stateOf.get(n.id)) visit(n.id); });

        return back;

    }

    function layout(graph) {

        const back = splitBackEdges(graph);
        const forward = graph.edges.filter(e => !back.has(e));

        // Rank: longest path from an entry point.
        const rank = new Map(graph.nodes.map(n => [n.id, 0]));
        for (let pass = 0; pass < graph.nodes.length; pass++) {
            let changed = false;
            forward.forEach(e => {
                if (rank.get(e.target) < rank.get(e.source) + 1) {
                    rank.set(e.target, rank.get(e.source) + 1);
                    changed = true;
                }
            });
            if (!changed) break;
        }
        // End boxes sit on the last layer.
        const last = Math.max(...rank.values());
        graph.nodes.forEach(n => {
            if (n.type === "end" && !forward.some(e => e.source === n.id)) {
                rank.set(n.id, last);
            }
        });

        const layers = [];
        graph.nodes.forEach(n => {
            const r = rank.get(n.id);
            (layers[r] = layers[r] || []).push(n.id);
        });
        for (let i = 0; i < layers.length; i++) {
            layers[i] = layers[i] || [];
        }

        // Order within layers: barycentre sweeps (fewer crossings).
        const position = new Map();
        const index = () => layers.forEach(layer => layer.forEach((id, i) => position.set(id, i)));
        index();
        const neighbours = (id, up) => forward
            .filter(e => (up ? e.target === id : e.source === id))
            .map(e => position.get(up ? e.source : e.target));
        for (let sweep = 0; sweep < 4; sweep++) {
            const down = sweep % 2 === 0;
            const sequence = down ? layers.slice(1) : layers.slice(0, -1).reverse();
            sequence.forEach(layer => {
                const score = new Map(layer.map(id => {
                    const ns = neighbours(id, down);
                    return [id, ns.length ? ns.reduce((a, b) => a + b, 0) / ns.length : position.get(id)];
                }));
                layer.sort((a, b) => score.get(a) - score.get(b));
            });
            index();
        }

        // Concept maps with a crowded layer read better left to right.
        const horizontal = graph.kind === "concept" && Math.max(...layers.map(l => l.length)) > 3;

        // Box sizes.
        const boxes = new Map();
        graph.nodes.forEach(n => {
            const weight = ["start", "end"].includes(n.type) || isRoot(graph, n) ? 700 : 600;
            const maxWidth = n.type === "decision" ? MAX_TEXT_WIDTH * 0.8 : MAX_TEXT_WIDTH;
            const lines = wrap(n.label, maxWidth, weight);
            const textW = Math.max(...lines.map(l => textWidth(l, weight)));
            let w = Math.max(MIN_WIDTH, textW + PAD_X * 2);
            let h = lines.length * LINE_HEIGHT + PAD_Y * 2;
            if (n.type === "decision") {
                // The text must fit inside the diamond.
                w = Math.max(140, textW * 1.55 + PAD_X * 2);
                h = Math.max(72, lines.length * LINE_HEIGHT * 1.7 + PAD_Y * 2);
            }
            else if (n.type === "input" || n.type === "output") {
                w += 24;
            }
            else if (n.type === "start" || n.type === "end") {
                w = Math.max(96, textW + PAD_X * 2.4);
            }
            boxes.set(n.id, { node: n, lines, weight, w, h });
        });

        // rank axis / cross axis sizes
        const along = id => (horizontal ? boxes.get(id).w : boxes.get(id).h);
        const across = id => (horizontal ? boxes.get(id).h : boxes.get(id).w);
        const crossGap = horizontal ? NODE_GAP * 0.6 : NODE_GAP;
        const rankGap = horizontal ? LAYER_GAP * 1.3 : LAYER_GAP;

        const layerSize = layers.map(layer => Math.max(0, ...layer.map(along)));
        const layerSpan = layers.map(layer =>
            layer.reduce((sum, id) => sum + across(id), 0) + crossGap * Math.max(0, layer.length - 1));
        const widest = Math.max(...layerSpan);

        let rankPos = 0;
        layers.forEach((layer, r) => {
            let cross = (widest - layerSpan[r]) / 2;
            layer.forEach(id => {
                const b = boxes.get(id);
                const c = cross + across(id) / 2;            // centre on the cross axis
                const m = rankPos + layerSize[r] / 2;         // centre on the rank axis
                b.cx = horizontal ? m : c;
                b.cy = horizontal ? c : m;
                cross += across(id) + crossGap;
            });
            rankPos += layerSize[r] + rankGap;
        });

        // Edge routes.
        const crossOf = id => (horizontal ? boxes.get(id).cy : boxes.get(id).cx);
        const lowOf = id => crossOf(id) - across(id) / 2;
        const highOf = id => crossOf(id) + across(id) / 2;
        const routes = [];
        let lowLanes = 0;
        let highLanes = 0;

        const point = (m, c) => (horizontal ? [m, c] : [c, m]);
        const rankStart = id => (horizontal ? boxes.get(id).cx - boxes.get(id).w / 2 : boxes.get(id).cy - boxes.get(id).h / 2);
        const rankEnd = id => (horizontal ? boxes.get(id).cx + boxes.get(id).w / 2 : boxes.get(id).cy + boxes.get(id).h / 2);

        graph.edges.forEach(e => {
            const rs = rank.get(e.source);
            const rt = rank.get(e.target);
            const isBack = back.has(e) || rt <= rs;

            // Boxes between the two layers that a straight line could hit.
            const between = layers.slice(Math.min(rs, rt) + (isBack ? 0 : 1), Math.max(rs, rt) + (isBack ? 1 : 0)).flat()
                .filter(id => id !== e.source && id !== e.target);
            const lo = Math.min(crossOf(e.source), crossOf(e.target));
            const hi = Math.max(crossOf(e.source), crossOf(e.target));
            const blocked = between.some(id => highOf(id) > lo - 4 && lowOf(id) < hi + 4);

            if (!isBack && (rt - rs === 1 || !blocked)) {
                // Straight down (or across) as a smooth curve.
                const [x1, y1] = point(rankEnd(e.source), crossOf(e.source));
                const [x2, y2] = point(rankStart(e.target), crossOf(e.target));
                routes.push({ edge: e, kind: "curve", points: [[x1, y1], [x2, y2]], back: false });
                return;
            }

            // Beside everything, in a lane outside all the boxes it passes.
            // Loops prefer the low side and long jumps the high side, but
            // a side is used only if no box of the two end layers lies
            // between the box and the lane; otherwise the line leaves and
            // enters through the gaps between layers.
            const layerOf = id => layers[rank.get(id)];
            const freeLow = id => layerOf(id).every(o => o === id || crossOf(o) > crossOf(id));
            const freeHigh = id => layerOf(id).every(o => o === id || crossOf(o) < crossOf(id));
            const lowOk = freeLow(e.source) && freeLow(e.target);
            const highOk = freeHigh(e.source) && freeHigh(e.target);
            const useLow = isBack ? (lowOk || !highOk) : (lowOk && !highOk);
            const direct = useLow ? lowOk : highOk;

            const span = layers.slice(Math.min(rs, rt), Math.max(rs, rt) + 1).flat();
            let lane;
            if (useLow) {
                lowLanes += 1;
                lane = Math.min(...span.map(lowOf)) - CHANNEL_GAP * lowLanes;
            }
            else {
                highLanes += 1;
                lane = Math.max(...span.map(highOf)) + CHANNEL_GAP * highLanes;
            }

            let points;
            if (direct) {
                const side = useLow ? lowOf : highOf;
                const sm = horizontal ? boxes.get(e.source).cx : boxes.get(e.source).cy;
                const tm = horizontal ? boxes.get(e.target).cx : boxes.get(e.target).cy;
                points = [point(sm, side(e.source)), point(sm, lane), point(tm, lane), point(tm, side(e.target))];
            }
            else {
                // out of the source's far side, along the gap, round the
                // lane, back along the gap before the target, and in
                const nudge = id => crossOf(id) + (useLow ? -1 : 1) * across(id) / 4;
                const out = rankEnd(e.source) + rankGap / 2;
                const into = rankStart(e.target) - rankGap / 2;
                points = [
                    point(rankEnd(e.source), nudge(e.source)), point(out, nudge(e.source)),
                    point(out, lane), point(into, lane),
                    point(into, nudge(e.target)), point(rankStart(e.target), nudge(e.target))
                ];
            }
            routes.push({ edge: e, kind: "lane", back: isBack, points });
        });

        // The drawing is sized by everything in it (boxes, lanes and
        // detours below the last layer), with a margin all round.
        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        const include = (x, y) => {
            minX = Math.min(minX, x); maxX = Math.max(maxX, x);
            minY = Math.min(minY, y); maxY = Math.max(maxY, y);
        };
        boxes.forEach(b => {
            include(b.cx - b.w / 2, b.cy - b.h / 2);
            include(b.cx + b.w / 2, b.cy + b.h / 2);
        });
        // lane labels are 20 px high and up to ~70 px wide
        routes.forEach(r => r.points.forEach(([x, y]) => {
            include(x - (r.edge.label ? 40 : 0), y - (r.edge.label ? 12 : 0));
            include(x + (r.edge.label ? 40 : 0), y + (r.edge.label ? 12 : 0));
        }));
        const dx = MARGIN - minX;
        const dy = MARGIN - minY;
        boxes.forEach(b => { b.cx += dx; b.cy += dy; });
        routes.forEach(r => { r.points = r.points.map(([x, y]) => [x + dx, y + dy]); });

        return {
            boxes,
            routes,
            horizontal,
            width: Math.ceil(maxX - minX + MARGIN * 2),
            height: Math.ceil(maxY - minY + MARGIN * 2)
        };

    }

    function isRoot(graph, node) {
        return graph.kind === "concept" && node === graph.nodes[0];
    }

    /* ================= DRAWING ================= */

    function el(name, attributes = {}, parent = null) {
        const element = document.createElementNS(SVG_NS, name);
        Object.entries(attributes).forEach(([k, v]) => element.setAttribute(k, v));
        if (parent) parent.appendChild(element);
        return element;
    }

    // An orthogonal path with rounded corners.
    function lanePath(points, radius = 10) {
        let d = `M ${points[0][0]} ${points[0][1]}`;
        for (let i = 1; i < points.length - 1; i++) {
            const [px, py] = points[i - 1];
            const [x, y] = points[i];
            const [nx, ny] = points[i + 1];
            const inLen = Math.hypot(x - px, y - py);
            const outLen = Math.hypot(nx - x, ny - y);
            const r = Math.min(radius, inLen / 2, outLen / 2);
            const ax = x - ((x - px) / (inLen || 1)) * r;
            const ay = y - ((y - py) / (inLen || 1)) * r;
            const bx = x + ((nx - x) / (outLen || 1)) * r;
            const by = y + ((ny - y) / (outLen || 1)) * r;
            d += ` L ${ax} ${ay} Q ${x} ${y} ${bx} ${by}`;
        }
        const end = points[points.length - 1];
        return `${d} L ${end[0]} ${end[1]}`;
    }

    function curvePath([[x1, y1], [x2, y2]], horizontal) {
        if (horizontal) {
            const mid = (x1 + x2) / 2;
            return `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`;
        }
        const mid = (y1 + y2) / 2;
        return `M ${x1} ${y1} C ${x1} ${mid}, ${x2} ${mid}, ${x2} ${y2}`;
    }

    function shapeFor(b, graph, group) {

        const { w, h, cx, cy, node } = b;
        const x = cx - w / 2;
        const y = cy - h / 2;
        const cls = `dg-shape dg-${node.type}` + (isRoot(graph, node) ? " dg-root" : "") +
            (graph.kind === "concept" && !isRoot(graph, node) && b.depth === 1 ? " dg-branch" : "");

        switch (node.type) {
            case "start":
            case "end":
                return el("rect", { class: cls, x, y, width: w, height: h, rx: h / 2 }, group);
            case "decision":
                return el("polygon", {
                    class: cls,
                    points: `${cx},${y} ${x + w},${cy} ${cx},${y + h} ${x},${cy}`
                }, group);
            case "input":
            case "output": {
                const slant = 12;
                return el("polygon", {
                    class: cls,
                    points: `${x + slant},${y} ${x + w},${y} ${x + w - slant},${y + h} ${x},${y + h}`
                }, group);
            }
            default:
                return el("rect", { class: cls, x, y, width: w, height: h, rx: node.type === "concept" ? 14 : 10 }, group);
        }

    }

    function draw(graph, lay) {

        const svg = el("svg", {
            class: "dg-svg",
            viewBox: `0 0 ${lay.width} ${lay.height}`,
            role: "img",
            "aria-labelledby": "diagramSvgTitle"
        });
        const title = el("title", { id: "diagramSvgTitle" }, svg);
        title.textContent = `${graph.kind === "concept" ? "Concept map" : "Flowchart"} with ` +
            `${graph.nodes.length} boxes. The same content is listed in "Diagram as text".`;

        const defs = el("defs", {}, svg);
        [["dg-arrow", "dg-arrowhead"], ["dg-arrow-loop", "dg-arrowhead dg-arrowhead-loop"]].forEach(([id, cls]) => {
            const marker = el("marker", {
                id, viewBox: "0 0 10 10", refX: 9, refY: 5,
                markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse"
            }, defs);
            el("path", { d: "M 0 0 L 10 5 L 0 10 z", class: cls }, marker);
        });

        // Concept depth (for the branch style).
        if (graph.kind === "concept") {
            const root = graph.nodes[0].id;
            lay.boxes.forEach(b => { b.depth = 2; });
            lay.boxes.get(root).depth = 0;
            graph.edges.filter(e => e.source === root).forEach(e => { lay.boxes.get(e.target).depth = 1; });
        }

        const edgeLayer = el("g", { class: "dg-edges" }, svg);
        const labelLayer = el("g", { class: "dg-edge-labels" }, svg);
        let laneLabels = 0;

        lay.routes.forEach(route => {
            const d = route.kind === "curve" ? curvePath(route.points, lay.horizontal) : lanePath(route.points);
            el("path", {
                d,
                class: "dg-edge" + (route.back ? " dg-edge-loop" : ""),
                "marker-end": `url(#${route.back ? "dg-arrow-loop" : "dg-arrow"})`
            }, edgeLayer);

            if (route.edge.label) {
                const pts = route.points;
                const mid = Math.floor((pts.length - 1) / 2);
                const [a, b] = route.kind === "curve" ? pts : [pts[mid], pts[mid + 1]];
                let mx = (a[0] + b[0]) / 2;
                let my = (a[1] + b[1]) / 2;
                if (route.kind === "lane") {
                    // each lane label a little further along its lane
                    const step = (laneLabels++ % 4) * 28 - 42;
                    if (lay.horizontal) mx += step; else my += step;
                }
                const text = route.edge.label;
                const w = textWidth(text, 600) * (12 / FONT_SIZE) + 12;
                const g = el("g", { class: "dg-edge-label" + (route.back ? " dg-edge-label-loop" : "") }, labelLayer);
                el("rect", { x: mx - w / 2, y: my - 10, width: w, height: 20, rx: 10 }, g);
                const t = el("text", { x: mx, y: my + 4, "text-anchor": "middle" }, g);
                t.textContent = text;
            }
        });

        const nodeLayer = el("g", { class: "dg-nodes" }, svg);
        lay.boxes.forEach(b => {
            const g = el("g", { class: "dg-node" }, nodeLayer);
            shapeFor(b, graph, g);
            const top = b.cy - (b.lines.length * LINE_HEIGHT) / 2 + LINE_HEIGHT * 0.72;
            const text = el("text", {
                class: "dg-label" + (b.weight === 700 ? " dg-label-strong" : "") +
                    (isRoot(graph, b.node) ? " dg-label-on-dark" : ""),
                x: b.cx,
                y: top,
                "text-anchor": "middle"
            }, g);
            b.lines.forEach((line, i) => {
                const span = el("tspan", { x: b.cx, dy: i === 0 ? 0 : LINE_HEIGHT }, text);
                span.textContent = line;
            });
        });

        return svg;

    }

    /* ================= TEXT VERSION ================= */

    function textVersion(graph) {

        const list = document.createElement("ol");
        list.className = "diagram-text-list";
        const label = id => graph.byId.get(id).label;

        // Boxes in reading order: breadth-first from the entry points.
        const incoming = new Set(graph.edges.map(e => e.target));
        const queue = graph.nodes.filter(n => n.type === "start" || !incoming.has(n.id)).map(n => n.id);
        if (!queue.length) queue.push(graph.nodes[0].id);
        const seen = new Set(queue);
        const order = [];
        while (queue.length) {
            const id = queue.shift();
            order.push(id);
            graph.edges.filter(e => e.source === id && !seen.has(e.target)).forEach(e => {
                seen.add(e.target);
                queue.push(e.target);
            });
        }
        graph.nodes.forEach(n => { if (!seen.has(n.id)) order.push(n.id); });

        order.forEach(id => {
            const node = graph.byId.get(id);
            const item = document.createElement("li");
            const name = document.createElement("strong");
            name.textContent = node.label;
            item.appendChild(name);
            if (node.type !== "process" && node.type !== "concept") {
                item.append(` (${(TYPE_NAMES[node.type] || node.type).toLowerCase()})`);
            }
            const next = graph.edges.filter(e => e.source === id).map(e =>
                (e.label ? `${e.label}: ` : "") + label(e.target));
            if (next.length) {
                item.append(graph.kind === "concept" ? ` — related to ${next.join("; ")}` : ` → ${next.join("; ")}`);
            }
            list.appendChild(item);
        });

        return list;

    }

    function legend(graph) {

        const present = new Set(graph.nodes.map(n => (n.type === "end" ? "start" : n.type === "output" ? "input" : n.type)));
        const wrapEl = document.createElement("ul");
        wrapEl.className = "diagram-legend";
        if (graph.kind === "concept") {
            return null;
        }
        ["start", "process", "decision", "input"].filter(t => present.has(t)).forEach(type => {
            const item = document.createElement("li");
            item.innerHTML = `<span class="diagram-legend-swatch is-${type}" aria-hidden="true"></span>`;
            item.append(TYPE_NAMES[type]);
            wrapEl.appendChild(item);
        });
        if (graph.edges.some(e => e.label === "Repeat")) {
            const item = document.createElement("li");
            item.innerHTML = `<span class="diagram-legend-swatch is-loop" aria-hidden="true"></span>`;
            item.append("Repeats");
            wrapEl.appendChild(item);
        }
        return wrapEl.children.length > 1 ? wrapEl : null;

    }

    /* ================= ZOOM ================= */

    function applyZoom() {
        const svg = $("diagramViewport").querySelector("svg");
        if (!svg || !view.layout) return;
        svg.setAttribute("width", Math.round(view.layout.width * view.zoom));
        svg.setAttribute("height", Math.round(view.layout.height * view.zoom));
        $("diagramZoomLevel").textContent = `${Math.round(view.zoom * 100)}%`;
        $("diagramZoomOut").disabled = view.zoom <= MIN_ZOOM + 0.001;
        $("diagramZoomIn").disabled = view.zoom >= MAX_ZOOM - 0.001;
    }

    // Fit the width (never enlarged past 100%); in focus mode the
    // whole diagram fits the screen.
    function fitZoom() {
        const viewport = $("diagramViewport");
        if (!view.layout || !viewport.clientWidth) return 1;
        const width = (viewport.clientWidth - 2) / view.layout.width;
        const height = view.focus ? (viewport.clientHeight - 2) / view.layout.height : Infinity;
        return Math.max(MIN_ZOOM, Math.min(1, width, height));
    }

    function fit() {
        view.zoom = fitZoom();
        view.userZoomed = false;
        applyZoom();
    }

    function zoomBy(factor) {
        const viewport = $("diagramViewport");
        // keep the centre of the view in place
        const cx = (viewport.scrollLeft + viewport.clientWidth / 2) / view.zoom;
        const cy = (viewport.scrollTop + viewport.clientHeight / 2) / view.zoom;
        view.zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.zoom * factor));
        view.userZoomed = true;
        applyZoom();
        viewport.scrollLeft = cx * view.zoom - viewport.clientWidth / 2;
        viewport.scrollTop = cy * view.zoom - viewport.clientHeight / 2;
    }

    function setFocus(on) {
        const panel = $("diagramPanel");
        if (on === view.focus || (on && panel.hidden)) return;
        view.focus = on;
        panel.classList.toggle("is-focus", on);
        document.body.classList.toggle("diagram-focus-open", on);
        const button = $("diagramFocus");
        button.setAttribute("aria-pressed", String(on));
        button.setAttribute("aria-label", on ? "Close full screen" : "Open the diagram full screen");
        button.querySelector("span").textContent = on ? "Close" : "Focus";
        button.querySelector("use").setAttribute("href", on ? "#i-close" : "#i-expand");
        if (on) {
            // back to where the reader was, else to this button
            const active = document.activeElement;
            view.returnFocus = active && active !== document.body ? active : button;
            $("diagramViewport").focus();
        }
        else if (view.returnFocus && document.contains(view.returnFocus)) {
            view.returnFocus.focus();
        }
        fit();
    }

    /* ================= PANEL ================= */

    function setMessage(text, kind = "") {
        const message = $("diagramMessage");
        message.textContent = text;
        message.className = "diagram-message" + (kind ? ` is-${kind}` : "");
        message.hidden = !text;
    }

    function clearDrawing() {
        $("diagramViewport").innerHTML = "";
        $("diagramViewport").hidden = true;
        $("diagramTools").hidden = true;
        $("diagramText").hidden = true;
        $("diagramTextBody").innerHTML = "";
        $("diagramLegend").innerHTML = "";
        $("diagramNote").textContent = "";
        view.layout = null;
        view.diagram = null;
    }

    function hide() {
        setFocus(false);
        clearDrawing();
        $("diagramPanel").hidden = true;
    }

    function styleOf(data) {
        const content = data && typeof data.content === "object" ? data.content : {};
        return content.style || (data && data.preferences && data.preferences.style) || null;
    }

    // While the answer is being written: the Visual style says a diagram
    // will follow; the other styles show the offer of a visual already, its
    // button waiting for the saved answer. Either way the panel is there from
    // the start, so the answer text below it never moves while it is read.
    function pending(visual) {
        if (!visual) {
            offerVisual(null);
            return;
        }
        clearDrawing();
        $("diagramPanel").hidden = false;
        $("diagramPanel").setAttribute("aria-busy", "true");
        $("diagramMeta").textContent = "";
        setMessage("The diagram is drawn from the finished answer, after its claims have been checked.", "pending");
    }

    // The interaction and level an on-demand visual is for.
    function target(data) {
        const level = (data.content && data.content.level) || data.selected_level || data.level ||
            (data.preferences && data.preferences.level);
        return { id: data.interaction_id, level };
    }

    async function requestVisual(data, button) {
        const { id, level } = target(data);
        button.disabled = true;
        setMessage("Choosing and drawing the picture that explains this answer best…", "pending");
        try {
            const response = await fetch("/visuals", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ interaction_id: id, level })
            });
            const body = await response.json().catch(() => null);
            if (!response.ok || !body || !body.diagram) {
                throw new Error((body && body.message) || `Server returned ${response.status}`);
            }
            if (typeof NexoraApp !== "undefined" && NexoraApp.adoptVisual) {
                NexoraApp.adoptVisual(id, level, body.diagram);
            }
            else {
                show({ ...data, diagram: body.diagram });
            }
        }
        catch (error) {
            setMessage(`The visual could not be made: ${error.message}`, "error");
            button.disabled = false;
        }
    }

    // data null: the answer is still being written, the button waits for it
    function offerVisual(data) {
        const panel = $("diagramPanel");
        panel.hidden = false;
        panel.removeAttribute("aria-busy");
        clearDrawing();
        $("diagramMeta").textContent = "";
        setMessage("");
        const message = $("diagramMessage");
        message.hidden = false;
        message.className = "diagram-message diagram-offer";
        message.innerHTML = "";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn-secondary";
        button.textContent = "Show a visual explanation";
        if (data) {
            button.addEventListener("click", () => requestVisual(data, button));
        }
        else {
            button.disabled = true;
            button.title = "Available when the answer is finished";
        }
        message.appendChild(button);
        const note = document.createElement("span");
        note.textContent = " A picture drawn from this answer: a hierarchy, timeline, comparison, cycle and more.";
        message.appendChild(note);
    }

    function show(data) {

        // Boxes are sized by measuring text in the page font (Inter): drawn
        // before it has loaded, they would fit the fallback font instead.
        if (document.fonts && document.fonts.status !== "loaded") {
            document.fonts.ready.then(() => show(data));
            return;
        }

        const raw = data.diagram;
        if (styleOf(data) !== "visual" && !(raw && raw.available)) {
            if (data.interaction_id) {
                offerVisual(data);
            }
            else {
                hide();
            }
            return;
        }

        const panel = $("diagramPanel");
        panel.hidden = false;
        panel.removeAttribute("aria-busy");
        clearDrawing();

        if (raw === undefined) {
            $("diagramMeta").textContent = "";
            setMessage("This answer was saved before diagrams were added, so it has no diagram. " +
                       "Ask the question again with the Visual style to get one.", "empty");
            return;
        }

        if (!raw || raw.available !== true) {
            $("diagramMeta").textContent = "";
            const reason = String((raw && raw.error) || "it could not be created").replace(/\.+$/, "");
            setMessage(`No diagram for this level: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}. ` +
                       "The full explanation is below.", "empty");
            return;
        }

        if (raw.kind !== "flowchart" && raw.kind !== "concept") {
            showVisual(raw);
            return;
        }

        const graph = sanitize(raw);
        if (!graph) {
            setMessage("The diagram data for this level was incomplete, so it is not drawn. " +
                       "The full explanation is below.", "error");
            return;
        }

        try {
            view.layout = layout(graph);
            $("diagramViewport").appendChild(draw(graph, view.layout));
        }
        catch (error) {
            console.error("Diagram rendering failed:", error);
            clearDrawing();
            setMessage("The diagram could not be drawn in this browser. The full explanation is below.", "error");
            return;
        }

        view.diagram = raw;
        setMessage("");
        $("diagramViewport").hidden = false;
        $("diagramTools").hidden = false;

        const kind = graph.kind === "concept" ? "Concept map" : "Flowchart";
        $("diagramMeta").textContent = raw.method === "model"
            ? `${kind} · drafted by the local model from this answer`
            : `${kind} · built from the answer's ${raw.basis || "structure"}`;

        const legendEl = legend(graph);
        if (legendEl) {
            $("diagramLegend").appendChild(legendEl);
        }

        $("diagramTextBody").appendChild(textVersion(graph));
        $("diagramText").hidden = false;

        const removed = (raw.grounding && raw.grounding.removed) || [];
        $("diagramNote").textContent =
            "Every box uses wording from this answer" +
            (removed.length === 1 ? " (one box that was not has been left out)" :
             removed.length ? ` (${removed.length} boxes that were not have been left out)` : "") +
            ". The diagram adds no facts of its own and is not fact-checked separately; " +
            "the answer's claims are checked on the Hallucination Detection page.";

        // Fit once the panel has its width.
        requestAnimationFrame(fit);

    }

    // A format of visuals.py (hierarchy, timeline, comparison...), drawn by nexora-visual.js.
    function showVisual(raw) {
        const drawn = NexoraVisual.render(raw);
        if (!drawn) {
            setMessage("This visual could not be drawn in this browser. The full explanation is below.", "error");
            return;
        }
        view.layout = { width: drawn.width, height: drawn.height };
        view.diagram = raw;
        setMessage("");
        $("diagramViewport").appendChild(drawn.svg);
        $("diagramViewport").hidden = false;
        $("diagramTools").hidden = false;
        $("diagramMeta").textContent = `${drawn.name} · ${raw.method === "model"
            ? "chosen and drafted by the local model" : "built from the answer's structure"}` +
            (raw.reason ? ` · ${raw.reason}` : "");
        $("diagramTextBody").appendChild(drawn.text);
        $("diagramText").hidden = false;
        $("diagramNote").textContent = groundingNote(raw);
        requestAnimationFrame(fit);
    }

    function groundingNote(raw) {
        const removed = (raw.grounding && raw.grounding.removed) || [];
        return (raw.kind === "key_ideas" ? "These are the answer's own headings and key terms"
            : "Every label uses wording from this answer") +
            (removed.length === 1 ? " (one label that did not has been left out)" :
             removed.length ? ` (${removed.length} labels that did not have been left out)` : "") +
            ". The picture adds no facts of its own; the answer's claims are checked on the Hallucination Detection page.";
    }

    // Any visual into any container (the lesson page): static, sized to fit.
    function drawInto(container, raw) {
        container.innerHTML = "";
        if (!raw || !raw.available) {
            return false;
        }
        let svg = null, text = null, name = "";
        if (raw.kind === "flowchart" || raw.kind === "concept") {
            const graph = sanitize(raw);
            if (!graph) {
                return false;
            }
            const lay = layout(graph);
            svg = draw(graph, lay);
            svg.setAttribute("viewBox", `0 0 ${lay.width} ${lay.height}`);
            text = textVersion(graph);
            name = graph.kind === "concept" ? "Concept map" : "Flowchart";
        }
        else {
            const drawn = NexoraVisual.render(raw);
            if (!drawn) {
                return false;
            }
            ({ svg, text, name } = drawn);
        }
        svg.removeAttribute("width");
        svg.removeAttribute("height");
        svg.classList.add("vz-fit");
        const figure = document.createElement("figure");
        figure.className = "vz-figure";
        // on a narrow screen the picture keeps a readable size and scrolls in its own box
        const frame = document.createElement("div");
        frame.className = "vz-frame";
        frame.appendChild(svg);
        figure.appendChild(frame);
        const caption = document.createElement("figcaption");
        caption.textContent = `${name}${raw.reason ? ` · ${raw.reason}` : ""}. ${groundingNote(raw)}`;
        figure.appendChild(caption);
        const details = document.createElement("details");
        details.className = "diagram-text";
        const summary = document.createElement("summary");
        summary.textContent = "Visual as text";
        details.appendChild(summary);
        details.appendChild(text);
        figure.appendChild(details);
        container.appendChild(figure);
        return true;
    }

    function bind() {
        $("diagramZoomIn").addEventListener("click", () => zoomBy(ZOOM_STEP));
        $("diagramZoomOut").addEventListener("click", () => zoomBy(1 / ZOOM_STEP));
        $("diagramFit").addEventListener("click", fit);
        $("diagramFocus").addEventListener("click", () => setFocus(!view.focus));
        $("diagramBackdrop").addEventListener("click", () => setFocus(false));
        document.addEventListener("keydown", event => {
            if (event.key === "Escape" && view.focus) {
                event.preventDefault();
                setFocus(false);
            }
        });
        $("diagramViewport").addEventListener("keydown", event => {
            if (event.key === "+" || event.key === "=") { event.preventDefault(); zoomBy(ZOOM_STEP); }
            else if (event.key === "-") { event.preventDefault(); zoomBy(1 / ZOOM_STEP); }
            else if (event.key === "0") { event.preventDefault(); fit(); }
        });
        if ("ResizeObserver" in window) {
            new ResizeObserver(() => {
                if (view.layout && !view.userZoomed) fit();
            }).observe($("diagramViewport"));
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", bind);
    }
    else {
        bind();
    }

    return { show, pending, hide, sanitize, layout, drawInto };

})();
