// Places' Mercator canvas, with geometry supplied by the dashboard's filtered viewport.
(() => {
    const el = (id) => document.getElementById(id);
    const rad = Math.PI / 180;
    const mx = (lon) => (lon + 180) / 360;
    const my = (lat) => (1 - Math.asinh(Math.tan(lat * rad)) / Math.PI) / 2;
    const lon = (x) => x * 360 - 180;
    const lat = (y) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) / rad;
    const toRGB = (hex) =>
        hex
            .slice(1)
            .match(/../g)
            .map((channel) => parseInt(channel, 16));
    const cities = {
        London: [-0.128, 51.507],
        Birmingham: [-1.9, 52.479],
        Manchester: [-2.245, 53.48],
        Cardiff: [-3.18, 51.48],
        Glasgow: [-4.25, 55.86],
        Edinburgh: [-3.19, 55.95],
        Bristol: [-2.59, 51.45],
        Leeds: [-1.55, 53.8],
        Newcastle: [-1.61, 54.98],
        Aberdeen: [-2.09, 57.15],
        Inverness: [-4.22, 57.48],
        Plymouth: [-4.14, 50.37],
        Norwich: [1.3, 52.63],
        Lerwick: [-1.15, 60.15],
        Swansea: [-3.94, 51.62],
    };

    // Decode the compact arrays returned by /hex-data once at the network boundary.
    function decodePin([reference, longitude, latitude, severity, road]) {
        return { reference, longitude, latitude, severity, road };
    }

    function decodeHex([count, fatal, serious, , district, road, longitude, latitude, ring, before, after]) {
        return { count, fatal, serious, district, road, longitude, latitude, ring, before, after };
    }

    const delta = (row) => row.after - row.before;
    const signed = (n) => (n > 0 ? "+" : "") + n.toLocaleString("en-GB");
    async function json(url, signal) {
        const r = await fetch(url, { signal });
        if (!r.ok) throw Error(`HTTP ${r.status}`);
        return r.json();
    }

    function createViewportLoader(url, onLoaded, onError) {
        let timer;
        let activeRequest;

        function cancel() {
            clearTimeout(timer);
            activeRequest?.abort();
            activeRequest = undefined;
        }

        function load(filters, width, bounds) {
            cancel();
            const controller = new AbortController();
            activeRequest = controller;
            timer = setTimeout(async () => {
                let timedOut = false;
                const deadline = setTimeout(() => {
                    timedOut = true;
                    controller.abort();
                }, 15000);
                let data;
                try {
                    const query = new URLSearchParams({ ...filters, width, bounds });
                    data = await json(`${url}?${query}`, controller.signal);
                } catch {
                    if (activeRequest === controller) {
                        onError(timedOut ? "Map data took too long to load." : "Could not load map data.");
                    }
                    return;
                } finally {
                    clearTimeout(deadline);
                }
                if (activeRequest === controller && !controller.signal.aborted) {
                    onLoaded(data, width);
                }
            }, 100);
        }

        return { load, cancel };
    }

    function create(canvas, settings) {
        const ctx = canvas.getContext("2d"),
            legend = el("hex-legend"),
            tip = el("hex-tip");
        const tipText = el("hex-tip-text"),
            tipDistrict = el("hex-tip-district");
        const dialog = el("map-frame"),
            theatre = el("map-theatre");
        const size = el("hex-size");
        const mapData = el("map-data"),
            dataStatus = el("map-data-status");
        const dataScroll = el("map-data-scroll"),
            dataPages = el("map-data-pages");
        const previousPage = el("map-data-prev"),
            nextPage = el("map-data-next");
        const retry = el("hex-retry");
        const bar = document.createElement("i");
        const colors = settings.colors;
        const countColors = settings.count_colors.map(toRGB);
        const countGradient = `linear-gradient(to right in srgb, ${settings.count_colors.join(",")})`;
        const [decrease, neutral, increase] = settings.change_colors.map(toRGB);
        const changeGradient = `linear-gradient(to right,${settings.change_colors.join(",")})`;
        bar.setAttribute("aria-hidden", "true");
        const shape = new Path2D();
        let w, h, cx, cy, scale, filters, resets, drag, frame, selectedDistrict;
        let tipLayout;
        let minimum = 0;
        let page = 0,
            listed = [],
            ranked = [],
            listingKey = "";
        let legendKey = "";
        let rows = [],
            marks = [],
            pins = false,
            loading = true,
            error = "",
            landError = "";
        const sx = (x) => (x - cx) * scale + w / 2,
            sy = (y) => (y - cy) * scale + h / 2;
        const wx = (x) => cx + (x - w / 2) / scale,
            wy = (y) => cy + (y - h / 2) / scale;
        const national = [-8.1, 49.73, 2.2, 60.96];
        const tiles = new Map();

        function hexColour(t) {
            const p = t * (countColors.length - 1);
            const i = Math.min(Math.floor(p), countColors.length - 2);
            return `rgb(${countColors[i]
                .map((channel, k) => Math.round(channel + (countColors[i + 1][k] - channel) * (p - i)))
                .join(",")})`;
        }

        function changeColour(value, limit) {
            const end = value < 0 ? decrease : increase;
            const fraction = Math.min(1, Math.abs(value) / limit);
            return `rgb(${neutral.map((channel, i) => Math.round(channel + (end[i] - channel) * fraction)).join(",")})`;
        }

        function comparisonYears() {
            const prefix = filters.month ? `${settings.months[filters.month - 1]} ` : "";
            return `${prefix}${filters.then} → ${prefix}${filters.now}`;
        }

        function drawStreets() {
            const z = Math.max(0, Math.min(19, Math.round(Math.log2(scale / 256))));
            const n = 2 ** z;
            let failed = false;
            for (let x = Math.max(0, Math.floor(wx(0) * n)); x < Math.min(n, Math.ceil(wx(w) * n)); x++) {
                for (let y = Math.max(0, Math.floor(wy(0) * n)); y < Math.min(n, Math.ceil(wy(h) * n)); y++) {
                    const key = `${z}/${x}/${y}`;
                    let img = tiles.get(key);
                    if (!img) {
                        img = new Image();
                        img.crossOrigin = "anonymous";
                        img.onload = img.onerror = paint;
                        img.src = `https://tile.openstreetmap.org/${key}.png`;
                    }
                    tiles.delete(key);
                    tiles.set(key, img);
                    if (img.complete && img.naturalWidth) {
                        const left = Math.round(sx(x / n)),
                            top = Math.round(sy(y / n));
                        ctx.drawImage(
                            img,
                            left,
                            top,
                            Math.round(sx((x + 1) / n)) - left,
                            Math.round(sy((y + 1) / n)) - top,
                        );
                    } else if (img.complete) failed = true;
                }
            }
            while (tiles.size > 192) tiles.delete(tiles.keys().next().value);
            return failed;
        }

        function fit() {
            const [west, south, east, north] =
                settings.extents[filters.district] && filters.district !== "all"
                    ? settings.extents[filters.district]
                    : national;
            cx = (mx(west) + mx(east)) / 2;
            cy = (my(south) + my(north)) / 2;
            scale = Math.min(
                3e7,
                (w - 30) / Math.max(1e-8, mx(east) - mx(west)),
                (h - 35) / Math.max(1e-8, my(south) - my(north)),
            );
        }

        function draw() {
            frame = null;
            if (!w || !h || !scale) return;
            const ratio = canvas.width / w;
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
            ctx.fillStyle = colors["map-water"];
            ctx.fillRect(0, 0, w, h);
            ctx.save();
            ctx.translate(w / 2 - cx * scale, h / 2 - cy * scale);
            ctx.scale(scale, scale);
            ctx.fillStyle = "#f3f3e7";
            ctx.fill(shape, "evenodd");
            ctx.strokeStyle = "#9ead9d";
            ctx.lineWidth = 0.95 / scale;
            ctx.stroke(shape);
            ctx.restore();

            const tileError = drawStreets();
            const compare = Boolean(filters?.then);
            const shown = compare ? rows.filter((row) => row.before >= minimum) : rows;
            const maxChange = compare ? shown.reduce((v, r) => Math.max(v, Math.abs(delta(r))), 1) : 1;
            const max = pins ? 1 : rows.reduce((largest, row) => Math.max(largest, row.count), 1);
            marks = [];
            for (const row of shown) {
                const x = sx(mx(row.longitude)),
                    y = sy(my(row.latitude));
                ctx.beginPath();
                if (pins) {
                    ctx.arc(x, y, 4, 0, 2 * Math.PI);
                    ctx.fillStyle = colors.ink;
                } else {
                    row.ring.forEach(([lng, lt], i) => {
                        const a = sx(mx(lng)),
                            b = sy(my(lt));
                        if (i) ctx.lineTo(a, b);
                        else ctx.moveTo(a, b);
                    });
                    ctx.closePath();
                    ctx.fillStyle = compare
                        ? changeColour(delta(row), maxChange)
                        : hexColour(Math.log(row.count) / Math.log(Math.max(2, max)));
                }
                ctx.globalAlpha = pins ? 1 : 0.86;
                ctx.fill();
                ctx.globalAlpha = 1;
                ctx.strokeStyle = pins ? colors.paper : colors.muted;
                ctx.lineWidth = pins ? 1.4 : 0.8;
                ctx.stroke();
                if (x >= 0 && x <= w && y >= 0 && y <= h) marks.push({ x, y, row });
            }
            const used = [];
            if (tileError)
                for (const [name, [lng, lt]] of Object.entries(cities)) {
                    const x = sx(mx(lng)) + 5,
                        y = sy(my(lt)) - 5;
                    if (
                        x < 0 ||
                        x > w ||
                        y < 8 ||
                        y > h ||
                        used.some(([a, b]) => Math.abs(a - x) < 66 && Math.abs(b - y) < 13)
                    )
                        continue;
                    used.push([x, y]);
                    ctx.font = "11px system-ui";
                    ctx.lineWidth = 3;
                    ctx.strokeStyle = "#f3f3e9ee";
                    ctx.strokeText(name, x, y);
                    ctx.fillStyle = "#34463f";
                    ctx.fillText(name, x, y);
                }
            const status =
                error ||
                (loading
                    ? "Loading collisions…"
                    : !shown.length
                      ? "No matching mapped collisions in this view"
                      : pins
                        ? "Collision pins · one per incident"
                        : "");
            const period = compare ? comparisonYears() : "";
            const nextLegend = JSON.stringify([status, period, maxChange, max, tileError, landError]);
            if (nextLegend !== legendKey) {
                legendKey = nextLegend;
                legend.dataset.state = error ? "error" : "ready";
                if (status) legend.textContent = status;
                else if (compare) {
                    bar.style.background = changeGradient;
                    legend.replaceChildren(
                        `Change in collisions · ${period}`,
                        document.createElement("br"),
                        signed(-maxChange),
                        bar,
                        signed(maxChange),
                    );
                } else if (max === 1) legend.textContent = "1 collision per hexagon";
                else {
                    bar.style.background = countGradient;
                    legend.replaceChildren(
                        "Collisions per hexagon (log scale)",
                        document.createElement("br"),
                        "1",
                        bar,
                        max.toLocaleString("en-GB"),
                    );
                }
                if (tileError) legend.append(" · Street tiles unavailable");
                if (landError) legend.append(` · ${landError}`);
            }
            if (mapData.open) showMapData();
        }

        const number = (value) => value.toLocaleString("en-GB");
        const coordinates = (latitude, longitude) => `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`;
        const severityLabel = (value) => ({ 1: "Fatal", 2: "Serious", 3: "Slight" })[value] || "Unrecorded";
        const pageSize = 25;

        function showMapData() {
            const compare = Boolean(filters.then);
            const phase = loading
                ? "Loading visible map data…"
                : error || (!marks.length ? "No matching map data in this view." : "");
            const current = phase ? [] : marks.map((mark) => mark.row);
            const changed = current.length !== listed.length || current.some((row, i) => row !== listed[i]);
            if (changed) {
                listed = current;
                ranked = compare
                    ? [...listed].sort((a, b) => Math.abs(delta(b)) - Math.abs(delta(a)))
                    : pins
                      ? listed
                      : [...listed].sort((a, b) => b.count - a.count);
                page = 0;
            }
            const start = page * pageSize;
            const end = Math.min(start + pageSize, ranked.length);
            const noun = pins ? "collision pins" : "hexagons";
            const period = compare ? ` · ${comparisonYears()}` : "";
            const status =
                phase ||
                `${number(start + 1)}–${number(end)} of ${number(ranked.length)} visible ${noun}${period}`;
            const key = JSON.stringify([status, pins, filters.then, filters.now]);
            if (!changed && key === listingKey) return;
            listingKey = key;
            if (dataStatus.textContent !== status) dataStatus.textContent = status;
            dataScroll.hidden = Boolean(phase);
            dataPages.hidden = ranked.length <= pageSize;
            previousPage.setAttribute("aria-disabled", String(!page));
            nextPage.setAttribute("aria-disabled", String(end >= ranked.length));
            if (phase) {
                el("map-data-rows").replaceChildren();
                return;
            }

            const columns = pins
                ? ["Collision reference", "Road", "Location (°N, °E)", "Severity"]
                : [
                      "Leading district",
                      "Most frequent road",
                      "Centre (°N, °E)",
                      ...(compare
                          ? [String(filters.then), String(filters.now), "Change"]
                          : ["Collisions", "Fatal", "Serious"]),
                  ];
            el("map-data-head").replaceChildren(
                ...columns.map((label) => {
                    const cell = document.createElement("th");
                    cell.scope = "col";
                    cell.textContent = label;
                    return cell;
                }),
            );
            el("map-data-rows").replaceChildren(
                ...ranked.slice(start, end).map((row) => {
                    const location = coordinates(row.latitude, row.longitude);
                    const values = pins
                        ? [row.reference, row.road, location, severityLabel(row.severity)]
                        : [
                              settings.names[row.district] || row.district,
                              row.road,
                              location,
                              ...(compare
                                  ? [number(row.before), number(row.after), signed(delta(row))]
                                  : [number(row.count), number(row.fatal), number(row.serious)]),
                          ];
                    const tr = document.createElement("tr");
                    values.forEach((value, i) => {
                        const cell = document.createElement(i ? "td" : "th");
                        if (!i) cell.scope = "row";
                        cell.textContent = value;
                        tr.append(cell);
                    });
                    return tr;
                }),
            );
        }

        mapData.ontoggle = () => {
            if (mapData.open && filters) showMapData();
        };
        for (const [button, step] of [
            [previousPage, -1],
            [nextPage, 1],
        ]) {
            button.onclick = () => {
                if (button.getAttribute("aria-disabled") === "true") return;
                page += step;
                showMapData();
            };
        }
        function paint() {
            if (!frame) frame = requestAnimationFrame(draw);
        }

        function finishRefresh() {
            loading = false;
            retry.removeAttribute("aria-disabled");
            paint();
        }

        const viewport = createViewportLoader(
            settings.url,
            (data, width) => {
                pins = width === 0;
                rows = data.map(pins ? decodePin : decodeHex);
                // The API takes flat-to-flat metres; diameter spans opposite vertices.
                const diameterKm = (2 * width) / (Math.sqrt(3) * 1000);
                const diameter = diameterKm.toLocaleString("en-GB", { maximumFractionDigits: 2 });
                size.textContent = pins ? "Individual pins" : `Hex diameter: ${diameter} km`;
                size.hidden = false;
                if (document.activeElement === retry) canvas.focus({ preventScroll: true });
                retry.hidden = true;
                finishRefresh();
            },
            (message) => {
                rows = [];
                error = message;
                size.hidden = true;
                retry.hidden = false;
                finishRefresh();
            },
        );

        function refresh() {
            if (!filters || !w || !h || !scale) return;
            tip.hidden = true;
            loading = true;
            error = "";
            paint();
            const metres = (15 * 40075000 * Math.cos(lat(cy) * rad)) / scale;
            const width =
                !filters.then && scale >= 8e5
                    ? 0
                    : settings.widths.reduce((a, b) => (Math.abs(a - metres) < Math.abs(b - metres) ? a : b));
            const bounds = [lon(wx(-16)), lat(wy(h + 16)), lon(wx(w + 16)), lat(wy(-16))];
            viewport.load(filters, width, bounds);
        }
        retry.onclick = () => {
            if (loading) return;
            retry.setAttribute("aria-disabled", "true");
            refresh();
        };
        function resize() {
            const box = canvas.getBoundingClientRect();
            if (box.width <= 30 || box.height <= 35) return;
            tipLayout = undefined;
            const ratio = Math.min(devicePixelRatio || 1, 2);
            w = box.width;
            h = box.height;
            canvas.width = Math.round(w * ratio);
            canvas.height = Math.round(h * ratio);
            if (filters && !scale) fit();
            refresh();
        }
        function move(x, y) {
            cx = Math.max(mx(-11), Math.min(mx(4), x));
            cy = Math.max(my(62), Math.min(my(49), y));
            refresh();
        }
        function zoom(factor, x = w / 2, y = h / 2) {
            const a = wx(x),
                b = wy(y);
            scale = Math.max(
                Math.min(w / (mx(3) - mx(-9)), h / (my(49) - my(62))),
                Math.min(3e7, scale * factor),
            );
            move(a - (x - w / 2) / scale, b - (y - h / 2) / scale);
        }
        const xy = (e) => {
            const b = canvas.getBoundingClientRect();
            return [e.clientX - b.left, e.clientY - b.top];
        };
        const zoomStep = 1.25;
        canvas.onwheel = (e) => {
            e.preventDefault();
            const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? h : 1;
            const pixels = Math.max(-100, Math.min(100, e.deltaY * unit));
            if (pixels) zoom(Math.exp(-pixels * 0.0012), ...xy(e));
        };
        canvas.onkeydown = (e) => {
            const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
            if (d) {
                e.preventDefault();
                move(cx + (d[0] * w * 0.18) / scale, cy + (d[1] * h * 0.18) / scale);
            }
            if (["+", "=", "-"].includes(e.key)) {
                e.preventDefault();
                zoom(e.key === "-" ? 1 / zoomStep : zoomStep);
            }
        };
        function nearest(x, y, radius) {
            let best;
            for (const mark of marks) {
                const distance = Math.hypot(mark.x - x, mark.y - y);
                if (distance < radius) {
                    best = mark.row;
                    radius = distance;
                }
            }
            return best;
        }

        function hexAt(x, y) {
            // Exact boundaries keep a tap in an empty area from choosing a neighbour.
            const pointX = wx(x),
                pointY = wy(y);
            return marks.find(({ row }) => {
                let inside = false;
                const ring = row.ring;
                for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
                    const [a, b] = [mx(ring[i][0]), my(ring[i][1])];
                    const [c, d] = [mx(ring[j][0]), my(ring[j][1])];
                    if (b > pointY !== d > pointY && pointX < ((c - a) * (pointY - b)) / (d - b) + a)
                        inside = !inside;
                }
                return inside;
            })?.row;
        }

        function showTip(best, x, y, tapped = false) {
            tip.hidden = !best;
            if (!best) return;
            const canFilter = Boolean(tapped && filters.then && filters.district === "all");
            if (tipLayout?.row !== best || tipLayout.canFilter !== canFilter) {
                selectedDistrict = best.district;
                tipDistrict.hidden = !canFilter;
                tipText.textContent = filters.then
                    ? `${settings.names[best.district] || best.district} · ${best.road}\n${filters.then}: ${number(best.before)} collisions → ${filters.now}: ${number(best.after)} collisions\nChange: ${signed(delta(best))} collisions`
                    : pins
                      ? `${best.reference} · ${best.road}\n${severityLabel(best.severity)} collision`
                      : `${number(best.count)} collisions · ${number(best.fatal)} fatal, ${number(best.serious)} serious\nMost frequent road: ${best.road}`;
                tipLayout = { row: best, canFilter, width: tip.offsetWidth, height: tip.offsetHeight };
            }
            tip.style.left = Math.max(0, Math.min(w - tipLayout.width, x + 12)) + "px";
            tip.style.top = Math.max(0, Math.min(h - tipLayout.height, y + 12)) + "px";
        }

        function selectDistrict(district) {
            tip.hidden = true;
            window.dash_clientside.set_props("district", { value: district });
        }
        tipDistrict.onclick = () => {
            canvas.focus({ preventScroll: true });
            selectDistrict(selectedDistrict);
        };
        canvas.onpointerdown = (event) => {
            if (event.button !== 0 || drag || !scale) return;
            const [x, y] = xy(event);
            drag = { id: event.pointerId, x, y, cx, cy, moved: false };
            canvas.setPointerCapture(event.pointerId);
            tip.hidden = true;
        };
        canvas.onpointermove = (event) => {
            const [x, y] = xy(event);
            if (!drag) {
                if (event.pointerType === "mouse") showTip(nearest(x, y, pins ? 7 : 12), x, y);
                return;
            }
            if (drag.id !== event.pointerId) return;
            const dx = x - drag.x,
                dy = y - drag.y;
            if (!drag.moved && Math.hypot(dx, dy) <= 6) return;
            drag.moved = true;
            const scrollable = event.pointerType === "touch" && !dialog.matches(":modal");
            if (scrollable && Math.abs(dx) <= Math.abs(dy)) return;
            move(drag.cx - dx / scale, scrollable ? drag.cy : drag.cy - dy / scale);
        };
        canvas.onpointerup = (event) => {
            if (drag?.id !== event.pointerId) return;
            const [x, y] = xy(event);
            const tapped = !drag.moved && Math.hypot(x - drag.x, y - drag.y) <= 6;
            drag = null;
            if (!tapped || loading) return;
            if (event.pointerType !== "mouse") {
                showTip(pins ? nearest(x, y, 18) : hexAt(x, y), x, y, true);
            } else if (filters.then && filters.district === "all") {
                const hit = hexAt(x, y);
                if (hit) selectDistrict(hit.district);
            }
        };
        canvas.onlostpointercapture = (event) => {
            if (drag?.id === event.pointerId) drag = null;
        };
        canvas.onpointerleave = (event) => {
            if (event.pointerType === "mouse") tip.hidden = true;
        };
        el("hex-in").onclick = () => zoom(zoomStep);
        el("hex-out").onclick = () => zoom(1 / zoomStep);
        el("hex-home").onclick = () => {
            fit();
            refresh();
        };
        function setTheatre(expand) {
            dialog.close();
            if (expand) dialog.showModal();
            else dialog.show();
            theatre.textContent = expand ? "Exit full screen mode" : "Full screen mode";
            theatre.setAttribute("aria-pressed", String(expand));
            theatre.focus({ preventScroll: true });
        }
        theatre.onclick = () => setTheatre(!dialog.matches(":modal"));
        dialog.onkeydown = (e) => {
            if (e.key === "Escape" && dialog.matches(":modal")) {
                e.preventDefault();
                setTheatre(false);
            }
        };
        dialog.oncancel = (e) => {
            e.preventDefault();
            setTheatre(false);
        };
        json(settings.land)
            .then((land) => {
                for (const ring of land) {
                    ring.forEach(([x, y], i) =>
                        i ? shape.lineTo(mx(x), my(y)) : shape.moveTo(mx(x), my(y)),
                    );
                    shape.closePath();
                }
                paint();
            })
            .catch((e) => {
                landError = `Unable to load coastline: ${e.message}`;
                paint();
            });
        new ResizeObserver(resize).observe(canvas);
        return (next, count, baseline) => {
            minimum = Math.max(0, Math.floor(Number(baseline) || 0));
            if (JSON.stringify(next) === JSON.stringify(filters) && resets === count) {
                paint();
                return;
            }
            const refit = !filters || filters.district !== next.district || resets !== count;
            // A hidden canvas can skip resize; invalidate the previous request immediately.
            viewport.cancel();
            filters = next;
            resets = count;
            rows = [];
            marks = [];
            pins = false;
            size.hidden = true;
            if (refit) scale = null;
            resize();
        };
    }
    let update;
    window.dash_clientside = window.dash_clientside || {};
    window.dash_clientside.atlas = {
        mapView(view, year, severity, weather, district, resets, then, now, month, baseline, settings) {
            if (view !== "where" && view !== "compare") return window.dash_clientside.no_update;
            update ||= create(el("collision-map"), settings);
            const filters = { year, severity, weather, district };
            if (view === "compare")
                Object.assign(filters, { year: "all", then, now, month: month === "all" ? 0 : month });
            update(filters, resets, baseline);
            return true;
        },
    };
})();
