// Places' Mercator canvas, with geometry supplied by the dashboard's filtered viewport.
(() => {
    const el = id => document.getElementById(id);
    const rad = Math.PI / 180;
    const mx = lon => (lon + 180) / 360;
    const my = lat => (1 - Math.asinh(Math.tan(lat * rad)) / Math.PI) / 2;
    const lon = x => x * 360 - 180;
    const lat = y => Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) / rad;
    const colours = ["#fee838","#e1cc55","#c3b369","#a59c74","#8a8678",
                     "#707173","#575d6d","#3b496c","#123570","#00224e"];
    const rgb = colours.map(hex => hex.slice(1).match(/../g).map(c => parseInt(c,16)));
    function hexColour(t) {
        const p = t*(rgb.length-1), i = Math.min(Math.floor(p),rgb.length-2);
        return `rgb(${rgb[i].map((c,k) => Math.round(c+(rgb[i+1][k]-c)*(p-i))).join(",")})`;
    }
    const cities = {London:[-.128,51.507], Birmingham:[-1.900,52.479], Manchester:[-2.245,53.48],
        Cardiff:[-3.18,51.48], Glasgow:[-4.25,55.86], Edinburgh:[-3.19,55.95],
        Bristol:[-2.59,51.45], Leeds:[-1.55,53.80], Newcastle:[-1.61,54.98],
        Aberdeen:[-2.09,57.15], Inverness:[-4.22,57.48], Plymouth:[-4.14,50.37],
        Norwich:[1.30,52.63], Lerwick:[-1.15,60.15], Swansea:[-3.94,51.62]};

    const delta = row => row[10] - row[9];
    const signed = n => (n > 0 ? "+" : "") + n.toLocaleString("en-GB");
    function changeColour(value, limit) {
        const neutral = [238,238,235], end = value < 0 ? [33,102,172] : [187,80,23];
        const fraction = Math.min(1,Math.abs(value)/limit);
        return `rgb(${neutral.map((v,i)=>Math.round(v+(end[i]-v)*fraction)).join(",")})`;
    }

    async function json(url, signal) {
        const r = await fetch(url, {signal});
        if (!r.ok) throw Error(`HTTP ${r.status}`);
        return r.json();
    }

    function create(canvas, settings) {
        const ctx = canvas.getContext("2d"), legend = el("hex-legend"), tip = el("hex-tip");
        const size = el("hex-size");
        const bar = document.createElement("i");
        bar.setAttribute("aria-hidden","true");
        bar.style.background = `linear-gradient(to right in srgb, ${colours.join(",")})`;
        const shape = new Path2D();
        let w, h, cx, cy, scale, filters, resets, timer, request, drag, frame;
        let minimum = 0;
        let rows = [], marks = [], pins = false, loading = true, error = "", landError = "";
        const sx = x => (x - cx) * scale + w / 2, sy = y => (y - cy) * scale + h / 2;
        const wx = x => cx + (x - w / 2) / scale, wy = y => cy + (y - h / 2) / scale;
        const national = [-8.1, 49.73, 2.2, 60.96];
        const tiles = new Map();

        function drawStreets() {
            const z = Math.max(0, Math.min(19, Math.round(Math.log2(scale/256))));
            const n = 2 ** z;
            let failed = false;
            for(let x=Math.max(0,Math.floor(wx(0)*n)); x<Math.min(n,Math.ceil(wx(w)*n)); x++) {
                for(let y=Math.max(0,Math.floor(wy(0)*n)); y<Math.min(n,Math.ceil(wy(h)*n)); y++) {
                    const key = `${z}/${x}/${y}`;
                    let img = tiles.get(key);
                    if(!img) {
                        img = new Image();
                        img.crossOrigin = "anonymous";
                        img.onload = img.onerror = paint;
                        img.src = `https://tile.openstreetmap.org/${key}.png`;
                    }
                    tiles.delete(key); tiles.set(key,img);
                    if(img.complete && img.naturalWidth) {
                        const left = Math.round(sx(x/n)), top = Math.round(sy(y/n));
                        ctx.drawImage(img,left,top,Math.round(sx((x+1)/n))-left,Math.round(sy((y+1)/n))-top);
                    } else if(img.complete) failed = true;
                }
            }
            while(tiles.size>192) tiles.delete(tiles.keys().next().value);
            return failed;
        }

        function fit() {
            const [west,south,east,north] = settings.extents[filters.district] && filters.district !== "all"
                ? settings.extents[filters.district] : national;
            cx = (mx(west) + mx(east)) / 2; cy = (my(south) + my(north)) / 2;
            scale = Math.min(3e7, (w-30)/Math.max(1e-8,mx(east)-mx(west)),
                (h-35)/Math.max(1e-8,my(south)-my(north)));
        }

        function draw() {
            frame = null;
            if (!w || !h || !scale) return;
            const ratio = canvas.width / w;
            ctx.setTransform(ratio,0,0,ratio,0,0);
            ctx.fillStyle = "#e5eeea"; ctx.fillRect(0,0,w,h);
            ctx.save(); ctx.translate(w/2-cx*scale,h/2-cy*scale); ctx.scale(scale,scale);
            ctx.fillStyle = "#f3f3e7"; ctx.fill(shape,"evenodd");
            ctx.strokeStyle = "#9ead9d"; ctx.lineWidth = .95/scale; ctx.stroke(shape); ctx.restore();

            const tileError = drawStreets();
            const compare = Boolean(filters?.then);
            const shown = compare ? rows.filter(r=>r[9]>=minimum) : rows;
            const maxChange = compare ? shown.reduce((v,r)=>Math.max(v,Math.abs(delta(r))),1) : 1;
            const max = pins ? 1 : rows.reduce((v,r) => Math.max(v,r[0]),1);
            marks = [];
            for (const r of shown) {
                const x = sx(mx(r[pins?1:6])), y = sy(my(r[pins?2:7]));
                ctx.beginPath();
                if (pins) {
                    ctx.arc(x,y,4,0,2*Math.PI); ctx.fillStyle = "#172e43";
                } else {
                    r[8].forEach(([lng,lt],i) => {
                        const a = sx(mx(lng)), b = sy(my(lt));
                        if(i) ctx.lineTo(a,b); else ctx.moveTo(a,b);
                    });
                    ctx.closePath();
                    ctx.fillStyle = compare ? changeColour(delta(r),maxChange) : hexColour(Math.log(r[0])/Math.log(Math.max(2,max)));
                }
                ctx.globalAlpha = pins ? 1 : .86;
                ctx.fill(); ctx.globalAlpha = 1; ctx.strokeStyle = pins ? "#ffffff" : "#4e6171";
                ctx.lineWidth = pins ? 1.4 : .8; ctx.stroke();
                if(x>=0 && x<=w && y>=0 && y<=h) marks.push({x,y,r});
            }
            const used = [];
            if(tileError) for (const [name,[lng,lt]] of Object.entries(cities)) {
                const x=sx(mx(lng))+5, y=sy(my(lt))-5;
                if(x<0 || x>w || y<8 || y>h || used.some(([a,b])=>Math.abs(a-x)<66&&Math.abs(b-y)<13)) continue;
                used.push([x,y]);ctx.font="11px system-ui";ctx.lineWidth=3;ctx.strokeStyle="#f3f3e9ee";
                ctx.strokeText(name,x,y);ctx.fillStyle="#34463f";ctx.fillText(name,x,y);
            }
            const status = error || landError || (loading ? "Loading collisions…" : !shown.length
                ? "No matching mapped collisions in this view" : pins ? "Collision pins · one per incident" : "");
            if (status) legend.textContent = status;
            else if(compare) {
                bar.style.background="linear-gradient(to right,#2166ac,#eeeeeb,#bb5017)";
                legend.replaceChildren(`Change in collisions · ${filters.then} → ${filters.now}`,document.createElement("br"),
                                       signed(-maxChange),bar,signed(maxChange));
            }
            else if (max === 1) legend.textContent = "1 collision per hexagon";
            else legend.replaceChildren("Collisions per hexagon (log scale)", document.createElement("br"),
                                        "1", bar, max.toLocaleString("en-GB"));
            if(!compare) bar.style.background = `linear-gradient(to right in srgb, ${colours.join(",")})`;
            if(compare && el("comparison-map-table").open) showRanking();
            if(tileError) legend.append(" · Street tiles unavailable");
        }
        function showRanking() {
            const ranked = marks.map(m=>m.r).sort((a,b)=>Math.abs(delta(b))-Math.abs(delta(a))).slice(0,10);
            el("comparison-map-rows").replaceChildren(...ranked.map(r=>{
                const tr=document.createElement("tr");
                for(const value of [settings.names[r[4]] || r[4],r[5],r[7].toFixed(4)+", "+r[6].toFixed(4),
                                    r[9],r[10],signed(delta(r))]) {
                    const td=document.createElement("td"); td.textContent=value; tr.append(td);
                }
                return tr;
            }));
        }
        el("comparison-map-table").ontoggle=paint;
        function paint() { if (!frame) frame = requestAnimationFrame(draw); }

        function refresh() {
            if (!filters || !w || !h || !scale) return;
            tip.hidden = true; clearTimeout(timer); request?.abort();
            const controller = new AbortController(); request = controller;
            loading = true; error = ""; paint();
            timer = setTimeout(async () => {
                const metres = 15 * 40075000 * Math.cos(lat(cy)*rad) / scale;
                const width = !filters.then && scale >= 8e5 ? 0 : settings.widths.reduce((a,b) =>
                    Math.abs(a-metres)<Math.abs(b-metres)?a:b);
                const bounds = [lon(wx(-16)),lat(wy(h+16)),lon(wx(w+16)),lat(wy(-16))];
                try {
                    const data = await json(settings.url+"?"+new URLSearchParams({...filters,width,bounds}),
                                            controller.signal);
                    if (controller.signal.aborted) return;
                    rows = data; pins = width === 0;
                    // The API takes flat-to-flat metres; diameter spans opposite vertices.
                    const diameterKm = 2 * width / (Math.sqrt(3) * 1000);
                    size.textContent = pins ? "Individual pins" : `Hex diameter: ${diameterKm.toLocaleString("en-GB", {maximumFractionDigits: 2})} km`;
                    size.hidden = false;
                } catch (e) {
                    if (controller.signal.aborted) return;
                    rows = []; error = `Unable to load collisions: ${e.message}`;
                    size.hidden = true;
                }
                loading = false; paint();
            }, 100);
        }
        function resize() {
            const box = canvas.getBoundingClientRect();
            if (box.width<=30 || box.height<=35) return;
            const ratio = Math.min(devicePixelRatio || 1,2);
            w=box.width; h=box.height; canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);
            if(filters && !scale) fit();
            refresh();
        }
        function move(x,y) {
            cx=Math.max(mx(-11),Math.min(mx(4),x)); cy=Math.max(my(62),Math.min(my(49),y));
            refresh();
        }
        function zoom(factor,x=w/2,y=h/2) {
            const a=wx(x), b=wy(y);
            scale=Math.max(Math.min(w/(mx(3)-mx(-9)),h/(my(49)-my(62))),Math.min(3e7,scale*factor));
            move(a-(x-w/2)/scale,b-(y-h/2)/scale);
        }
        const xy = e => {const b=canvas.getBoundingClientRect();return [e.clientX-b.left,e.clientY-b.top];};
        const zoomStep = 1.25;
        canvas.onwheel=e=>{
            e.preventDefault();
            const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? h : 1;
            const pixels = Math.max(-100, Math.min(100, e.deltaY * unit));
            if (pixels) zoom(Math.exp(-pixels * .0012), ...xy(e));
        };
        canvas.onkeydown=e=>{
            const d={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
            if(d){e.preventDefault();move(cx+d[0]*w*.18/scale,cy+d[1]*h*.18/scale);}
            if(["+","=","-"].includes(e.key)){e.preventDefault();zoom(e.key==="-"?1/zoomStep:zoomStep);}
        };
        canvas.onpointerdown=e=>{drag=[...xy(e),cx,cy];canvas.setPointerCapture(e.pointerId);tip.hidden=true;};
        canvas.onpointermove=e=>{
            const [x,y]=xy(e);
            if(drag){move(drag[2]-(x-drag[0])/scale,drag[3]-(y-drag[1])/scale);return;}
            let best, dist=pins?7:12;
            for(const m of marks){const d=Math.hypot(m.x-x,m.y-y);if(d<dist){best=m.r;dist=d;}}
            tip.hidden=!best;
            if(best){
                tip.textContent=filters.then ?
                    `${settings.names[best[4]] || best[4]} · ${best[5]}\n${filters.then}: ${best[9]} collisions → ${filters.now}: ${best[10]} collisions\nChange: ${signed(delta(best))} collisions`
                    : pins ? `${best[0]} · ${best[4]}\n${["","Fatal","Serious","Slight"][best[3]]} collision`
                    : `${best[0]} collisions · ${best[1]} fatal, ${best[2]} serious\nMost frequent road: ${best[5]}`;
                tip.style.left=Math.max(0,Math.min(w-tip.offsetWidth,x+12))+"px";
                tip.style.top=Math.max(0,Math.min(h-tip.offsetHeight,y+12))+"px";
            }
        };
        canvas.onpointerup=e=>{
            if(!filters?.then || filters.district!=="all" || !drag) return;
            const [x,y]=xy(e);
            if(Math.hypot(x-drag[0],y-drag[1])>3) return;
            // Test the actual hexagon, so a click in an empty area never selects a neighbour.
            const hit=marks.find(({r})=>{
                const ring=r[8].map(([lng,lt])=>[sx(mx(lng)),sy(my(lt))]);
                let inside=false;
                for(let i=0,j=ring.length-1;i<ring.length;j=i++){
                    const [a,b]=ring[i],[c,d]=ring[j];
                    if((b>y)!==(d>y) && x<(c-a)*(y-b)/(d-b)+a) inside=!inside;
                }
                return inside;
            });
            if(hit) window.dash_clientside.set_props("district",{value:hit.r[4]});
        };
        canvas.onlostpointercapture=()=>{drag=null;};canvas.onpointerleave=()=>{tip.hidden=true;};
        el("hex-in").onclick=()=>zoom(zoomStep);el("hex-out").onclick=()=>zoom(1/zoomStep);
        el("hex-home").onclick=()=>{fit();refresh();};
        const dialog = el("map-frame"), theatre = el("map-theatre");
        function setTheatre(expand) {
            dialog.close();
            if (expand) dialog.showModal(); else dialog.show();
            theatre.textContent = expand ? "Exit theatre mode" : "Theatre mode";
            theatre.setAttribute("aria-pressed", String(expand));
            theatre.focus({preventScroll:true});
        }
        theatre.onclick=()=>setTheatre(!dialog.matches(":modal"));
        dialog.onkeydown=e=>{
            if(e.key==="Escape" && dialog.matches(":modal")){
                e.preventDefault();setTheatre(false);
            }
        };
        dialog.oncancel=e=>{e.preventDefault();setTheatre(false);};
        json(settings.land).then(land=>{
            for(const ring of land){ring.forEach(([x,y],i)=>i?shape.lineTo(mx(x),my(y)):shape.moveTo(mx(x),my(y)));shape.closePath();}
            paint();
        }).catch(e=>{landError=`Unable to load coastline: ${e.message}`;paint();});
        new ResizeObserver(resize).observe(canvas);
        return (next, count, baseline)=>{
            minimum = Math.max(0, Math.floor(Number(baseline) || 0));
            if(JSON.stringify(next)===JSON.stringify(filters) && resets===count) {paint();return;}
            const refit=!filters || filters.district!==next.district || resets!==count;
            filters=next;resets=count;rows=[];marks=[];pins=false;size.hidden=true;
            if(refit) scale=null;
            resize();
        };
    }
    let update;
    window.dash_clientside = window.dash_clientside || {};
    window.dash_clientside.atlas = {mapView(view,year,severity,weather,district,resets,then,now,month,baseline,settings){
        if(view!=="where" && view!=="compare") return window.dash_clientside.no_update;
        update ||= create(el("collision-map"),settings);
        const filters={year,severity,weather,district};
        if(view==="compare") Object.assign(filters,{year:"all",then,now,month:month==="all"?0:month});
        update(filters,resets,baseline);
        return true;
    }};
})();
