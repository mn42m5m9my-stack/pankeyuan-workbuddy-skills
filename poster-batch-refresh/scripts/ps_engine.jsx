// =====================================================================
// poster-batch-refresh :: Photoshop engine
// ---------------------------------------------------------------------
// PURE ASCII ONLY. Same reason as the AI engine: ExtendScript uses the
// system code page, non-ASCII makes it fail silently.
//
// Modes:
//   "probe" : dump canvas + every layer (text content, font, size, bounds)
//   "apply" : replace text by layer name / old content, swap image layers,
//             export the picture, save a copy of the PSD
//
// Hard-won facts encoded here (from the psd-batch-fill engine):
//   * a text layer RENAMES ITSELF when its contents change -> anchor by id
//   * saveAs to JPG flattens the doc -> must use exportDocument(SAVEFORWEB)
//   * textItem.size units are unreliable -> measure with layer.bounds
//   * layer.resize() does not update textItem.size -> never read it back
//   * locked layers throw on resize -> unlock first
//   * smart objects: replace via the placedLayerReplaceContents action
// =====================================================================

var ctxF = new File("__CTX__");
ctxF.open("r");
var ctxRaw = ctxF.read();
ctxF.close();
var CTX = eval("(" + ctxRaw + ")");

var LOGF = new File(CTX.logPath);
function log(m) {
    try { LOGF.open("a"); LOGF.writeln(m); LOGF.close(); } catch (e) {}
}
var RES_PATH = CTX.resultPath;

// ---------------------------------------------------------------- utils
function esc(s) {
    if (s === null || s === undefined) return "";
    s = String(s);
    var o = "";
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i), n = s.charCodeAt(i);
        if (c === '"') o += '\\"';
        else if (c === "\\") o += "\\\\";
        else if (c === "\r") o += "\\r";
        else if (c === "\n") o += "\\n";
        else if (c === "\t") o += "\\t";
        else if (n < 32) o += "";
        else o += c;
    }
    return o;
}
function js(s) { return '"' + esc(s) + '"'; }
function jn(v) {
    if (v === null || v === undefined) return "null";
    var n = Number(v);
    if (isNaN(n) || !isFinite(n)) return "null";
    return String(Math.round(n * 100) / 100);
}
function jb(v) { return (v === true) ? "true" : "false"; }

function writeResult(s) {
    try {
        var f = new File(RES_PATH);
        f.encoding = "UTF-8";
        f.open("w");
        f.write(s);
        f.close();
    } catch (e) { log("writeResult fail: " + e); }
}

function px(v) { return v && v.as ? v.as("px") : Number(v); }
function r1(v) { return Math.round(v * 10) / 10; }

function norm(s) {
    if (s === null || s === undefined) return "";
    s = String(s);
    var out = "";
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i), n = s.charCodeAt(i);
        if (c === "\r" || c === "\n" || c === " " || c === "\u3000" || c === "\t") continue;
        if (n >= 0xff01 && n <= 0xff5e) c = String.fromCharCode(n - 0xfee0);
        else if (c === "\uff0d") c = "-";
        else if (c === "\u2014" || c === "\u2013" || c === "~" || c === "\uff5e") c = "-";
        out += c;
    }
    return out;
}

// -------------------------------------------------------------- layers
function eachLayer(container, cb, parentPath) {
    var items;
    try { items = container.layers; } catch (e) { return; }
    for (var i = 0; i < items.length; i++) {
        var l = items[i];
        var p = parentPath ? parentPath + "/" + l.name : l.name;
        cb(l, p);
        if (l.typename === "LayerSet") eachLayer(l, cb, p);
    }
}

var ID_MAP = {};   // name -> id, because names mutate with text content
var LAYERS = [];   // probe output

function layerById(doc, id) {
    var hit = null;
    eachLayer(doc, function (l) { if (!hit && l.id === id) hit = l; }, "");
    return hit;
}
function findLayer(doc, name) {
    var hit = null;
    eachLayer(doc, function (l) { if (!hit && l.name === name) hit = l; }, "");
    if (hit) {
        try { if (!ID_MAP[name]) ID_MAP[name] = hit.id; } catch (e) {}
        return hit;
    }
    var id = ID_MAP[name];
    return id ? layerById(doc, id) : null;
}
function layerBox(layer) {
    var b = layer.bounds;
    return [px(b[0]), px(b[1]), px(b[2]), px(b[3])];
}
function kindOf(layer) {
    try { return String(layer.kind); } catch (e) { return "UNKNOWN"; }
}

/* ---------------------------------------------------------------------
   Smart objects
   ---------------------------------------------------------------------
   A headline is often a smart object whose CONTENTS are live text. That is
   the best case: entering it, editing the text and saving back preserves
   every layer style, outline and shadow for free.

   entered via the "placedLayerEditContents" action, which opens a temporary
   <layerName>.psb. Saving that document writes the pixels back into the
   smart object. Not saving just leaves it untouched.
   --------------------------------------------------------------------- */
function findTextInside(container, wantName) {
    var hit = null;
    eachLayer(container, function (l) {
        if (hit) return;
        if (kindOf(l) !== "LayerKind.TEXT") return;
        if (wantName && l.name !== wantName) return;
        hit = l;
    }, "");
    return hit;
}

/* Read-only peek inside a smart object. Never saves, never alters content. */
function peekSmartObject(doc, soLayer) {
    var res = { ok: false, entered: false, texts: [], size: null, err: "" };
    var docCount = app.documents.length;
    try {
        doc.activeLayer = soLayer;
        executeAction(stringIDToTypeID("placedLayerEditContents"), new ActionDescriptor(), DialogModes.NO);
        if (app.documents.length <= docCount) {
            res.err = "enter failed: no document opened";
            return res;
        }
        res.entered = true;
        var inner = app.activeDocument;
        res.size = { w: px(inner.width), h: px(inner.height) };
        res.innerName = inner.name;
        /* A LINKED smart object opens the real file on disk, not a temp .psb.
           Editing that would modify a file shared with other documents, so it
           is reported and skipped instead of silently rewritten. */
        res.linked = false;
        try {
            var ip = inner.fullName ? inner.fullName.fsName : "";
            res.innerPath = ip;
            if (ip && ip.toLowerCase().indexOf(".psb") < 0) res.linked = true;
            if (ip && ip.toLowerCase().indexOf("temp") < 0 && ip.toLowerCase().indexOf("tmp") < 0
                && ip.toLowerCase().indexOf(".psb") < 0) res.linked = true;
        } catch (e) {}
        eachLayer(inner, function (l, path) {
            if (kindOf(l) !== "LayerKind.TEXT") return;
            var rec = { name: l.name, path: path };
            try { rec.contents = l.textItem.contents; } catch (e) {}
            try { rec.size = r1(l.textItem.size.as("px")); } catch (e) {}
            try { rec.box = layerBox(l).map(Math.round); } catch (e) {}
            res.texts.push(rec);
        }, "");
        res.ok = true;
        inner.close(SaveOptions.DONOTSAVECHANGES);
        app.activeDocument = doc;
    } catch (e) {
        res.err = String(e);
        // never leave a stray document open
        try {
            if (app.documents.length > docCount && app.activeDocument !== doc) {
                app.activeDocument.close(SaveOptions.DONOTSAVECHANGES);
            }
            app.activeDocument = doc;
        } catch (e2) {}
    }
    return res;
}

/* Edit text inside a smart object and write it back. */
function editSmartObjectText(doc, soLayer, innerLayerName, newText, opt) {
    var docCount = app.documents.length;
    var out = { ok: false, err: "" };
    try {
        doc.activeLayer = soLayer;
        executeAction(stringIDToTypeID("placedLayerEditContents"), new ActionDescriptor(), DialogModes.NO);
        if (app.documents.length <= docCount) {
            out.err = "enter failed";
            return out;
        }
        var inner = app.activeDocument;
        var innerCanvas = { w: px(inner.width), h: px(inner.height) };
        var target = findTextInside(inner, innerLayerName);
        if (!target) {
            inner.close(SaveOptions.DONOTSAVECHANGES);
            app.activeDocument = doc;
            out.err = "no text layer inside smart object" + (innerLayerName ? " named " + innerLayerName : "");
            return out;
        }
        var before = "";
        try { before = target.textItem.contents; } catch (e) {}
        // reuse the same wrap/shrink/backdrop-free logic; plaques do not exist
        // inside a smart object, so pass an empty fill list
        var r = replaceTextLayer(target, newText, opt, [], innerCanvas);
        r.innerOld = before;
        r.innerLayer = target.name;
        r.innerCanvas = innerCanvas;
        inner.close(SaveOptions.SAVECHANGES);
        app.activeDocument = doc;
        out.ok = true;
        out.info = r;
    } catch (e) {
        out.err = String(e);
        try {
            if (app.documents.length > docCount && app.activeDocument !== doc) {
                app.activeDocument.close(SaveOptions.DONOTSAVECHANGES);
            }
            app.activeDocument = doc;
        } catch (e2) {}
    }
    return out;
}

// --------------------------------------------------------------- probe
function doProbe() {
    var doc = app.activeDocument;
    var o = [];
    o.push('{"ok":true,"doc":{"name":' + js(doc.name) +
           ',"w":' + jn(px(doc.width)) + ',"h":' + jn(px(doc.height)) +
           ',"res":' + jn(doc.resolution) +
           ',"mode":' + js(String(doc.mode)) +
           ',"path":' + js(doc.fullName ? doc.fullName.fsName : "") + '}');

    var idx = 0;
    var SO_REFS = [];
    eachLayer(doc, function (l, path) {
        var rec = { i: idx++, name: l.name, path: path, kind: kindOf(l) };
        try { rec.visible = l.visible; } catch (e) {}
        try { rec.opacity = l.opacity; } catch (e) {}
        try { rec.locked = l.allLocked; } catch (e) {}
        try { rec.isGroup = (l.typename === "LayerSet"); } catch (e) {}
        try {
            var b = layerBox(l);
            rec.box = [Math.round(b[0]), Math.round(b[1]), Math.round(b[2]), Math.round(b[3])];
            rec.w = Math.round(b[2] - b[0]);
            rec.h = Math.round(b[3] - b[1]);
            rec.cx = Math.round((b[0] + b[2]) / 2);
            rec.cy = Math.round((b[1] + b[3]) / 2);
            /* How much of the canvas this layer covers. This is the single
               most useful signal for "can this be replaced as a block":
               a headline sits on its own layer covering a small slice,
               a merged background covers everything and cannot be split. */
            var cw0 = px(doc.width), ch0 = px(doc.height);
            if (cw0 > 0 && ch0 > 0) {
                rec.areaRatio = Math.round((rec.w * rec.h) / (cw0 * ch0) * 1000) / 1000;
            }
        } catch (e) {}

        // text layers carry the payload we need to match on
        if (rec.kind === "LayerKind.TEXT") {
            try {
                var ti = l.textItem;
                rec.text = ti.contents;
                rec.font = String(ti.font);
                try { rec.size = r1(ti.size.as("px")); } catch (e) {}
                try { rec.justification = String(ti.justification).split(".").pop(); } catch (e) {}
                try { rec.tracking = ti.tracking; } catch (e) {}
                try { rec.color = String(ti.color.rgb.hexValue); } catch (e) {}
            } catch (e) { log("text meta err " + l.name + ": " + e); }
        }
        // smart objects may hold live text inside: note them for the deep pass
        if (rec.kind === "LayerKind.SMARTOBJECT") {
            rec.smart = true;
            SO_REFS.push({ idx: LAYERS.length, layer: l, name: l.name });
        }
        LAYERS.push(rec);
    }, "");

    /* Deep pass: step inside every smart object and see whether its contents
       are live text. This is what separates "can be re-worded for free" from
       "has to be rebuilt". Costs one temp document per smart object. */
    var SO_INFO = [];
    for (var si = 0; si < SO_REFS.length; si++) {
        var ref = SO_REFS[si];
        var peek = peekSmartObject(doc, ref.layer);
        SO_INFO.push({ idx: ref.idx, name: ref.name, peek: peek });
        LAYERS[ref.idx].so = peek;
        log("smart object '" + ref.name + "': entered=" + peek.entered +
            " texts=" + peek.texts.length + " err=" + peek.err);
    }

    o.push(',"canvas":{"w":' + jn(px(doc.width)) + ',"h":' + jn(px(doc.height)) + '}');
    o.push(',"layers":[');
    for (var i = 0; i < LAYERS.length; i++) {
        var r = LAYERS[i];
        if (i) o.push(",");
        o.push('{"i":' + r.i +
               ',"name":' + js(r.name) +
               ',"path":' + js(r.path) +
               ',"kind":' + js(r.kind) +
               ',"visible":' + jb(r.visible === true) +
               ',"opacity":' + jn(r.opacity) +
               ',"locked":' + jb(r.locked === true) +
               ',"isGroup":' + jb(r.isGroup === true) +
               ',"w":' + jn(r.w) + ',"h":' + jn(r.h) +
               ',"cx":' + jn(r.cx) + ',"cy":' + jn(r.cy) +
               ',"areaRatio":' + jn(r.areaRatio) +
               (r.box ? ',"box":[' + r.box.join(",") + ']' : ',"box":null') +
               (r.text !== undefined ? ',"text":' + js(r.text) : '') +
               (r.font !== undefined ? ',"font":' + js(r.font) : '') +
               (r.size !== undefined ? ',"size":' + jn(r.size) : '') +
               (r.justification !== undefined ? ',"justification":' + js(r.justification) : '') +
               (r.color !== undefined ? ',"color":' + js(r.color) : '') +
               (r.so ? (',"smartObject":{"entered":' + jb(r.so.entered === true) +
                        ',"ok":' + jb(r.so.ok === true) +
                        ',"err":' + js(r.so.err || "") +
                        ',"innerName":' + js(r.so.innerName || "") +
                        ',"innerPath":' + js(r.so.innerPath || "") +
                        ',"linked":' + jb(r.so.linked === true) +
                        ',"size":' + (r.so.size ? ('{"w":' + jn(r.so.size.w) + ',"h":' + jn(r.so.size.h) + '}') : 'null') +
                        ',"texts":[' + (function (arr) {
                            var z = [];
                            for (var q = 0; q < arr.length; q++) {
                                var it = arr[q];
                                z.push('{"name":' + js(it.name) + ',"path":' + js(it.path) +
                                       ',"contents":' + js(it.contents || "") +
                                       ',"size":' + jn(it.size) +
                                       ',"box":' + (it.box ? '[' + it.box.join(",") + ']' : 'null') + '}');
                            }
                            return z.join(",");
                        })(r.so.texts) + ']}') : '') +
               '}');
    }
    o.push("]}");
    return o.join("");
}

// --------------------------------------------------------------- apply
function unlockLayer(l) {
    try { if (l.allLocked) l.allLocked = false; } catch (e) {}
    try { if (l.positionLocked) l.positionLocked = false; } catch (e) {}
    try { if (l.pixelsLocked) l.pixelsLocked = false; } catch (e) {}
}

/* Replace text and keep the designer's alignment.
   A longer string must not push the block off-centre: anchor by the
   paragraph justification rather than by the bounding box. */
/* Visual weight of a character, used to estimate where a line should break.
   Measured widths differ per glyph; a weighted estimate lands within one
   character, which is enough because the result gets re-measured anyway. */
function charWeight(c) {
    var n = c.charCodeAt(0);
    if (n < 128) {
        if (c >= "0" && c <= "9") return 0.56;
        if ((c >= "a" && c <= "z") || (c >= "A" && c <= "Z")) return 0.58;
        if (c === "." || c === "-" || c === ":" || c === "," || c === "/" || c === " ") return 0.30;
        return 0.52;
    }
    if ("\uff0c\u3002\u3001\uff1b\uff1a\uff1f\uff01\u00b7\u2014\u2026\uff08\uff09\u300a\u300b".indexOf(c) >= 0) return 0.50;
    return 1.0;
}
function textWeight(s) {
    var w = 0;
    for (var i = 0; i < s.length; i++) w += charWeight(s.charAt(i));
    return w;
}

/* Break a too-wide single line into several lines instead of shrinking it.
   Shrinking a 20-character subtitle from 36px to 22px is technically fine
   and visually wrong: the hierarchy collapses. Wrapping keeps the weight. */
function wrapToWidth(layer, maxW, maxLines) {
    var ti = layer.textItem;
    var b = layerBox(layer);
    var w = b[2] - b[0];
    if (w <= maxW + 0.5) return 0;

    var txt = String(ti.contents).replace(/\r\n?/g, "\n").replace(/\n/g, "");
    if (txt.length < 2) return 0;
    var tw = textWeight(txt);
    if (tw <= 0) return 0;

    var wPerUnit = w / tw;
    var cap = maxW / wPerUnit;            // how many weight units fit on one line
    if (cap <= 0) return 0;

    // Prefer breaking after a separator: splitting "quan wu jia dian" down the
    // middle reads as a typo, breaking at the dot reads as design.
    var SEPS = "\u00b7\u2022|\/\-\uff0c\u3001 ";
    var lines = [], cur = "", curW = 0;
    for (var i = 0; i < txt.length; i++) {
        var ch = txt.charAt(i);
        var cwv = charWeight(ch);
        if (curW + cwv > cap && cur.length > 0) {
            // look back up to 35% of the line for a separator
            var back = Math.max(1, Math.floor(cur.length * 0.65));
            var cut = -1;
            for (var j = cur.length - 1; j >= back; j--) {
                if (SEPS.indexOf(cur.charAt(j)) >= 0) { cut = j; break; }
            }
            if (cut > 0 && cut < cur.length - 1) {
                lines.push(cur.substring(0, cut + 1));
                cur = cur.substring(cut + 1) + ch;
                curW = textWeight(cur);
            } else {
                lines.push(cur);
                cur = ch; curW = cwv;
            }
            if (lines.length >= maxLines - 1) {
                cur = cur + txt.substring(i + 1);
                break;
            }
        } else {
            cur += ch; curW += cwv;
        }
    }
    if (cur) lines.push(cur);
    if (lines.length < 2) return 0;

    ti.contents = lines.join("\r");
    return lines.length;
}

function replaceTextLayer(layer, newText, opt, fills, canvas) {
    unlockLayer(layer);
    var b0 = layerBox(layer);
    var ti = layer.textItem;
    var sizeBefore = 0;
    try { sizeBefore = r1(ti.size.as("px")); } catch (e) {}
    var just = "LEFT";
    try { just = String(ti.justification).split(".").pop(); } catch (e) {}

    /* Measure the plaque BEFORE the text changes. Its padding is the design
       intent and must be re-applied to the new string, not recomputed from
       the already-resized bar. */
    var back = null;
    if (opt && opt.follow !== false && fills && canvas) {
        var f = findBackdrop(b0, fills, canvas);
        if (f) {
            var fb = layerBox(f.layer);
            back = { layer: f.layer, name: f.name, box: fb,
                     padL: b0[0] - fb[0], padR: fb[2] - b0[2] };
        }
    }

    ti.contents = String(newText).replace(/\r\n?/g, "\n").replace(/\n/g, "\r");

    var baseW = b0[2] - b0[0];
    var baseH = b0[3] - b0[1];
    var maxW = (opt && opt.maxWidth) ? opt.maxWidth : baseW * ((opt && opt.maxGrow) ? Number(opt.maxGrow) : 1.15);
    if (canvas && canvas.w > 0) {
        var capW = canvas.w * 0.92;
        if (maxW > capW) maxW = capW;
    }
    var maxH = (opt && opt.maxHeight) ? opt.maxHeight : baseH * 1.42;

    /* Resize the plaque to fit the new string FIRST. Only if the plaque
       cannot take it -- because the bar would leave the canvas -- does the
       text get shrunk. Squeezing an address to 63% to protect a rectangle is
       the wrong trade: the address is the payload. */
    var backInfo = null;
    if (back) {
        var bn = layerBox(layer);
        var roomL = 6;
        var roomR = (canvas && canvas.w > 0) ? canvas.w - 6 : 1e9;
        var wantL, wantR;
        if (just === "CENTER") {
            var need = Math.max((bn[2] - bn[0]) / 2 + back.padR, (bn[2] - bn[0]) / 2 + back.padL);
            var halfW = back.box[2] - (back.box[0] + back.box[2]) / 2 + back.padR;
            var c0 = (back.box[0] + back.box[2]) / 2;
            var need2 = Math.max((bn[2] - bn[0]) / 2 + back.padL, (bn[2] - bn[0]) / 2 + back.padR);
            wantL = Math.max(roomL, c0 - need2);
            wantR = Math.min(roomR, c0 + need2);
        } else if (just === "RIGHT") {
            wantL = Math.max(roomL, bn[0] - back.padL);
            wantR = back.box[2];
        } else {
            wantL = back.box[0];
            wantR = Math.min(roomR, bn[2] + back.padR);
        }
        if (wantR - wantL < 12) {
            wantL = back.box[0];
            wantR = Math.max(back.box[2], bn[2] + back.padR);
        }

        var oldW = back.box[2] - back.box[0];
        var newW = wantR - wantL;
        if (oldW > 0 && Math.abs(newW - oldW) > 1.5) {
            try {
                var anchor = (just === "RIGHT") ? AnchorPosition.TOPRIGHT : AnchorPosition.TOPLEFT;
                back.layer.resize(newW / oldW * 100, 100, anchor);
                var nb = layerBox(back.layer);
                var dx = (just === "RIGHT") ? (wantR - nb[2]) : (wantL - nb[0]);
                if (Math.abs(dx) > 0.5) back.layer.translate(dx, 0);
                backInfo = { name: back.name,
                             fromW: Math.round(oldW), toW: Math.round(newW),
                             padL: Math.round(back.padL), padR: Math.round(back.padR) };
            } catch (e) { log("backdrop resize err: " + e); }
        }
        // the room the plaque ended up with is the real ceiling for the text
        var avail = wantR - back.padR - bn[0];
        if (avail > maxW) maxW = avail;
        for (var fi = 0; fi < fills.length; fi++) {
            try { fills[fi].box = layerBox(fills[fi].layer); } catch (e) {}
        }
    }

    // 1) wrapping beats shrinking: it keeps the type size
    var wrapped = 0;
    if (opt && opt.wrap) {
        var linesAllowed = (opt.maxLines && Number(opt.maxLines) > 1) ? Number(opt.maxLines) : 2;
        try { wrapped = wrapToWidth(layer, maxW, linesAllowed); } catch (e) { log("wrap err: " + e); }
        if (wrapped) maxH = (opt && opt.maxHeight) ? opt.maxHeight : baseH * (wrapped * 1.30 + 0.15);
    }

    // 2) shrink, but never below the floor
    var floor = (opt && opt.shrinkFloor) ? Number(opt.shrinkFloor) : 0.55;
    var shrunk = false;
    var totalScale = 1;
    for (var pass = 0; pass < 10; pass++) {
        var b = layerBox(layer);
        var w = b[2] - b[0], h = b[3] - b[1];
        if (w <= 0 || h <= 0) break;
        var k = 1;
        if (maxW > 0 && w > maxW + 0.6) k = Math.min(k, maxW / w);
        if (maxH > 0 && h > maxH + 0.6) k = Math.min(k, maxH / h);
        if (k >= 0.995) break;
        var eff = Math.max(k * 0.985, floor);
        if (eff >= 0.995) break;
        try { layer.resize(eff * 100, eff * 100, AnchorPosition.TOPLEFT); } catch (e) { break; }
        totalScale *= eff;
        shrunk = true;
    }

    // 3) re-anchor on the axis the designer used
    var bf = layerBox(layer);
    var dxr = 0, dyr = b0[1] - bf[1];
    if (just === "CENTER") dxr = ((b0[0] + b0[2]) / 2) - ((bf[0] + bf[2]) / 2);
    else if (just === "RIGHT") dxr = b0[2] - bf[2];
    else dxr = b0[0] - bf[0];
    if (Math.abs(dxr) > 0.5 || Math.abs(dyr) > 0.5) {
        try { layer.translate(dxr, dyr); } catch (e) { log("translate err: " + e); }
    }

    var fin = layerBox(layer);
    var ratio = totalScale;
    return {
        old: "", newText: String(newText),
        sizeBefore: sizeBefore, sizeAfter: Math.round(sizeBefore * totalScale * 10) / 10,
        shrinkRatio: Math.round(ratio * 100) / 100,
        w: Math.round(fin[2] - fin[0]), h: Math.round(fin[3] - fin[1]),
        beforeW: Math.round(b0[2] - b0[0]), beforeH: Math.round(b0[3] - b0[1]),
        just: just, shrunk: shrunk, wrapped: wrapped,
        severe: (ratio < 0.78),
        backdrop: backInfo,
        overflow: (fin[2] - fin[0]) > maxW + 0.6
    };
}

/* Select an ellipse, used to clip a square QR image into the round badge the
   designer drew. Photoshop has no selection.selectEllipse(), so this goes
   through the standard "setd" action with an Elps descriptor. */
function selectEllipse(cx, cy, rx, ry) {
    try { doc_selectionDeselect(); } catch (e) {}
    var d = new ActionDescriptor();
    var r0 = new ActionReference();
    r0.putProperty(charIDToTypeID("Chnl"), charIDToTypeID("fsel"));
    d.putReference(charIDToTypeID("null"), r0);
    var r1 = new ActionReference();
    r1.putEnumerated(charIDToTypeID("Chnl"), charIDToTypeID("Chnl"), charIDToTypeID("Elps"));
    d.putReference(charIDToTypeID("T   "), r1);
    var box = new ActionDescriptor();
    box.putUnitDouble(charIDToTypeID("Left"), charIDToTypeID("#Pxl"), cx - rx);
    box.putUnitDouble(charIDToTypeID("Top "), charIDToTypeID("#Pxl"), cy - ry);
    box.putUnitDouble(charIDToTypeID("Rght"), charIDToTypeID("#Pxl"), cx + rx);
    box.putUnitDouble(charIDToTypeID("Btom"), charIDToTypeID("#Pxl"), cy + ry);
    d.putObject(charIDToTypeID("T   "), charIDToTypeID("Elps"), box);
    executeAction(charIDToTypeID("setd"), d, DialogModes.NO);
}

var _maskDoc = null;
function doc_selectionDeselect() {
    try { app.activeDocument.selection.deselect(); } catch (e) {}
}

/* Turn the current selection into a layer mask (Reveal Selection). */
function maskFromSelection() {
    var d = new ActionDescriptor();
    d.putClass(charIDToTypeID("Nw  "), charIDToTypeID("Chnl"));
    var r = new ActionReference();
    r.putEnumerated(charIDToTypeID("Chnl"), charIDToTypeID("Chnl"), charIDToTypeID("Msk "));
    d.putReference(charIDToTypeID("At  "), r);
    d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("UsrM"), charIDToTypeID("RvlS"));
    executeAction(charIDToTypeID("Mk  "), d, DialogModes.NO);
    doc_selectionDeselect();
}

function replaceImageLayer(doc, layer, imgPath, opt) {
    var b0 = layerBox(layer);
    var isSmart = (kindOf(layer) === "LayerKind.SMARTOBJECT");

    if (isSmart && !(opt && opt.forcePlace)) {
        try {
            doc.activeLayer = layer;
            var d = new ActionDescriptor();
            d.putPath(charIDToTypeID("null"), new File(imgPath));
            executeAction(stringIDToTypeID("placedLayerReplaceContents"), d, DialogModes.NO);
            return { ok: true, method: "smartReplace", box: b0 };
        } catch (e) {
            log("smart replace failed, falling back: " + e);
        }
    }

    // generic path: hide the original, place the new one, fit to its box
    try { layer.visible = false; } catch (e) {}
    /* a QR badge is often built from several layers (white disc + code + ring).
       "hide" lets the config retire all of them so the new artwork replaces
       the whole badge instead of stacking on top of leftovers. */
    if (opt && opt.hide) {
        for (var hi = 0; hi < opt.hide.length; hi++) {
            var hl = findLayer(doc, opt.hide[hi]);
            if (hl) { try { hl.visible = false; } catch (e) {} }
            else log("hide target not found: " + opt.hide[hi]);
        }
    }
    var desc = new ActionDescriptor();
    desc.putPath(charIDToTypeID("null"), new File(imgPath));
    desc.putEnumerated(charIDToTypeID("FTcs"), charIDToTypeID("QCSt"), charIDToTypeID("Qcsa"));
    executeAction(charIDToTypeID("Plc "), desc, DialogModes.NO);
    var nl = doc.activeLayer;
    try { nl.name = (layer.name + "_new"); } catch (e) {}

    var bw = b0[2] - b0[0], bh = b0[3] - b0[1];
    var b = layerBox(nl);
    var iw = b[2] - b[0], ih = b[3] - b[1];
    if (iw > 0 && ih > 0) {
        var mode = (opt && opt.mode) || "contain";
        var k = (mode === "cover") ? Math.max(bw / iw, bh / ih) : Math.min(bw / iw, bh / ih);
        if (Math.abs(k - 1) > 0.002) {
            try { nl.resize(k * 100, k * 100, AnchorPosition.MIDDLECENTER); } catch (e) {}
        }
        var nb = layerBox(nl);
        var dx = ((b0[0] + b0[2]) / 2) - ((nb[0] + nb[2]) / 2);
        var dy = ((b0[1] + b0[3]) / 2) - ((nb[1] + nb[3]) / 2);
        if (Math.abs(dx) > 0.3 || Math.abs(dy) > 0.3) {
            try { nl.translate(dx, dy); } catch (e) {}
        }
    }
    // clip to the round badge the original artwork used
    if (opt && opt.mask === "circle") {
        try {
            var mb = layerBox(nl);
            selectEllipse((mb[0] + mb[2]) / 2, (mb[1] + mb[3]) / 2,
                          (mb[2] - mb[0]) / 2, (mb[3] - mb[1]) / 2);
            maskFromSelection();
        } catch (e) { log("circle mask failed: " + e); }
    }
    return { ok: true, method: "hide+place", box: b0, newLayer: nl.name };
}

/* ---------------------------------------------------------------------
   Backdrop follow
   ---------------------------------------------------------------------
   Poster captions sit on a plaque: a dark rounded bar with "venue" on it.
   When the venue changes from "B1F" to a full address, the text outgrows
   the plaque and either hangs off its right edge or gets shrunk to fit.
   Shrinking is wrong -- the address is the payload.

   So: find the fill layer the text sits on, measure the padding the
   designer left on each side, and after the text changes re-apply that
   same padding. Works in both directions (shorter text pulls the bar in).
*/
function collectFillLayers(doc) {
    var out = [];
    eachLayer(doc, function (l) {
        var k = kindOf(l);
        if (k !== "LayerKind.SOLIDFILL" && k !== "LayerKind.GRADIENTFILL" && k !== "LayerKind.PATTERNFILL") return;
        if (l.typename === "LayerSet") return;
        if (!l.visible) return;
        try {
            var b = layerBox(l);
            if (b[2] - b[0] <= 0 || b[3] - b[1] <= 0) return;
            out.push({ layer: l, box: b, area: (b[2] - b[0]) * (b[3] - b[1]), name: l.name });
        } catch (e) {}
    }, "");
    return out;
}

/* Pick the tightest fill layer that the text block sits inside. */
function findBackdrop(textBox, fills, canvas) {
    var cx = (textBox[0] + textBox[2]) / 2;
    var cy = (textBox[1] + textBox[3]) / 2;
    var best = null;
    for (var i = 0; i < fills.length; i++) {
        var f = fills[i];
        var b = f.box;
        // the text centre must be inside the plaque
        if (cx < b[0] || cx > b[2] || cy < b[1] || cy > b[3]) continue;
        // a plausible plaque: not the whole canvas, not smaller than the text
        if (b[2] - b[0] < (textBox[2] - textBox[0])) continue;
        if (f.area > canvas.w * canvas.h * 0.85) continue;
        if (!best || f.area < best.area) best = f;
    }
    return best;
}

/* Move the plaque's right (or left) edge so the ORIGINAL padding survives. */
function followBackdrop(textBox, fills, canvas, mode) {
    var f = findBackdrop(textBox, fills, canvas);
    if (!f) return null;

    var b = layerBox(f.layer);
    var padL = textBox[0] - b[0];
    var padR = b[2] - textBox[2];
    var padT = textBox[1] - b[1];
    var padB = b[3] - textBox[3];

    // only horizontal: growing a plaque vertically breaks the layout rhythm
    var left = b[0], right = b[2];
    if (mode === "right") left = textBox[0] - padL;
    else right = textBox[2] + padR;

    var wantW = right - left;
    var haveW = b[2] - b[0];
    if (Math.abs(wantW - haveW) < 1.5) return null;
    if (wantW < 12) return null;

    var sx = wantW / haveW * 100;
    try {
        // anchor the edge that must not move
        var anchor = (mode === "right") ? AnchorPosition.TOPRIGHT : AnchorPosition.TOPLEFT;
        f.layer.resize(sx, 100, anchor);
        // resize() scales about the anchor; nudge so the fixed edge lands right
        var nb = layerBox(f.layer);
        var dx = (mode === "right") ? (right - nb[2]) : (left - nb[0]);
        if (Math.abs(dx) > 0.5) f.layer.translate(dx, 0);
        return { name: f.name, from: [b[0], b[1], b[2], b[3]], to: [left, b[1], right, b[3]],
                 padL: Math.round(padL), padR: Math.round(padR) };
    } catch (e) {
        log("backdrop resize err: " + e);
        return null;
    }
}

function saveOut(doc, outPath, fmt, quality) {
    var f = new File(outPath);
    var folder = f.parent;
    if (!folder.exists) folder.create();
    var opts = new ExportOptionsSaveForWeb();
    opts.optimized = true;
    opts.embedColorProfile = true;
    if (String(fmt).toLowerCase() === "png") {
        opts.format = SaveDocumentType.PNG;
        opts.PNG8 = false;
        opts.transparency = false;
    } else {
        var q = quality || 10;
        opts.format = SaveDocumentType.JPEG;
        opts.quality = (q <= 12) ? Math.round(q / 12 * 100) : q;
    }
    doc.exportDocument(f, ExportType.SAVEFORWEB, opts);
    return f.exists;
}

function doApply() {
    var doc = app.activeDocument;
    CTX.canvas = { w: px(doc.width), h: px(doc.height) };
    var rep = { ok: true, file: doc.name, texts: [], images: [], warnings: [], errors: [] };
    var jobs = CTX.textJobs || [];
    var imgJobs = CTX.imageJobs || [];
    var used = {};
    // snapshot the plaques before touching text: their padding is the design
    var FILLS = collectFillLayers(doc);

    for (var j = 0; j < jobs.length; j++) {
        var job = jobs[j];

        // ---- smart-object branch: edit the text INSIDE the object ----
        if (job.smartObject) {
            var soLayer = job.layer ? findLayer(doc, job.layer) : null;
            if (!soLayer) {
                rep.warnings.push("smart object not found: " + (job.layer || "?"));
                continue;
            }
            var soRes = editSmartObjectText(doc, soLayer, job.innerLayer || "", job["new"], job);
            if (!soRes.ok) {
                rep.errors.push("smart object edit failed (" + (job.field || job.layer) + "): " + soRes.err);
                continue;
            }
            var inf = soRes.info;
            inf.field = job.field;
            inf.layer = job.layer || "";
            inf.innerLayer = inf.innerLayer || "";
            inf.smartObject = true;
            if (inf.overflow) rep.warnings.push("inside smart object still wide: " + job.field);
            if (inf.severe) {
                rep.warnings.push("inside smart object shrank to " +
                    Math.round(inf.shrinkRatio * 100) + "% (" + job.field + ")");
            }
            rep.texts.push(inf);
            // the object's pixels changed; plaque snapshot may be stale
            FILLS = collectFillLayers(doc);
            continue;
        }

        var layer = null;

        // 1) layer name (exact)
        if (job.layer) layer = findLayer(doc, job.layer);

        // 2) old content match
        if (!layer && job.old) {
            var want = norm(job.old);
            eachLayer(doc, function (l) {
                if (layer) return;
                try {
                    if (kindOf(l) !== "LayerKind.TEXT") return;
                    if (used[l.id]) return;
                    var c = norm(l.textItem.contents);
                    if (c === want) layer = l;
                } catch (e) {}
            }, "");
            if (!layer) {
                eachLayer(doc, function (l) {
                    if (layer) return;
                    try {
                        if (kindOf(l) !== "LayerKind.TEXT") return;
                        if (used[l.id]) return;
                        if (norm(l.textItem.contents).indexOf(want) >= 0) layer = l;
                    } catch (e) {}
                }, "");
            }
        }

        if (!layer) {
            rep.warnings.push("layer not found: field=" + job.field + " layer=" + (job.layer || "") + " old=" + (job.old || ""));
            continue;
        }
        try { used[layer.id] = true; } catch (e) {}
        // remember the id under both the configured name and the live name
        try { ID_MAP[job.layer || layer.name] = layer.id; } catch (e) {}

        try {
            var r = replaceTextLayer(layer, job["new"], job, FILLS, CTX.canvas);
            r.field = job.field;
            r.layer = job.layer || "";
            if (r.overflow) rep.warnings.push("still wide after shrink: " + job.field);
            if (r.severe) {
                rep.warnings.push(
                    "text shrank to " + Math.round(r.shrinkRatio * 100) + "% (" + job.field +
                    "): new copy is much longer than the original, consider trimming it or enabling wrap");
            }
            rep.texts.push(r);
        } catch (e) {
            rep.errors.push("text fail (" + job.field + "): " + e);
        }
    }

    for (var k = 0; k < imgJobs.length; k++) {
        var ij = imgJobs[k];
        var il = null;
        if (ij.layer) il = findLayer(doc, ij.layer);
        if (!il && ij.oldFile) {
            // match by smart-object source name is not exposed by PS API;
            // fall back to size+position if the caller passed a box
            il = null;
        }
        if (!il) {
            rep.warnings.push("image layer not found: " + (ij.layer || ij.oldFile || "?"));
            continue;
        }
        try {
            var ir = replaceImageLayer(doc, il, ij.image, ij);
            ir.name = ij.layer || "";
            if (ir.ok) rep.images.push(ir);
            else rep.errors.push("image fail: " + ij.layer);
        } catch (e) {
            rep.errors.push("image fail (" + ij.layer + "): " + e);
        }
    }

    // export
    var outDir = new Folder(CTX.outDir);
    if (!outDir.exists) outDir.create();
    var base = CTX.baseName || doc.name.replace(/\.[^.]+$/, "");
    var ext = (String(CTX.format).toLowerCase() === "png") ? ".png" : ".jpg";
    var outPath = outDir.fsName + "/" + base + ext;
    try {
        rep.exported = saveOut(doc, outPath, CTX.format, CTX.quality);
        if (!rep.exported) rep.errors.push("export returned no file: " + outPath);
    } catch (e) {
        rep.errors.push("export failed: " + e);
    }

    // save a copy of the source (asCopy=true keeps the working doc untouched)
    if (CTX.saveSource) {
        try {
            var sp = new File(CTX.saveSource);
            if (sp.parent && !sp.parent.exists) sp.parent.create();
            var so = new PhotoshopSaveOptions();
            so.layers = true;
            so.embedColorProfile = true;
            doc.saveAs(sp, so, true);
            rep.savedSource = sp.fsName;
        } catch (e) {
            rep.errors.push("save source failed: " + e);
        }
    }

    // emit
    var o = [];
    o.push('{"ok":' + jb(rep.errors.length === 0) + ',"file":' + js(rep.file) +
           ',"exported":' + jb(rep.exported === true) +
           ',"savedSource":' + js(rep.savedSource || "") + ',"texts":[');
    for (var x = 0; x < rep.texts.length; x++) {
        var t = rep.texts[x];
        if (x) o.push(",");
        o.push('{"field":' + js(t.field) + ',"layer":' + js(t.layer) +
               ',"smartObject":' + jb(t.smartObject === true) +
               ',"innerLayer":' + js(t.innerLayer || "") +
               ',"innerOld":' + js(t.innerOld || "") +
               ',"new":' + js(t.newText) +
               ',"sizeBefore":' + jn(t.sizeBefore) + ',"sizeAfter":' + jn(t.sizeAfter) +
               ',"shrinkRatio":' + jn(t.shrinkRatio) +
               ',"beforeW":' + jn(t.beforeW) + ',"afterW":' + jn(t.w) +
               ',"beforeH":' + jn(t.beforeH) + ',"afterH":' + jn(t.h) +
               ',"just":' + js(t.just) + ',"shrunk":' + jb(t.shrunk) +
               ',"wrapped":' + jn(t.wrapped) +
               ',"severe":' + jb(t.severe) +
               ',"backdrop":' + (t.backdrop ? ('{"name":' + js(t.backdrop.name) +
                    ',"fromW":' + jn(t.backdrop.fromW) +
                    ',"toW":' + jn(t.backdrop.toW) +
                    ',"padL":' + jn(t.backdrop.padL) + ',"padR":' + jn(t.backdrop.padR) + '}') : 'null') +
               ',"overflow":' + jb(t.overflow) + '}');
    }
    o.push('],"images":[');
    for (var y = 0; y < rep.images.length; y++) {
        var im = rep.images[y];
        if (y) o.push(",");
        o.push('{"name":' + js(im.name) + ',"method":' + js(im.method) +
               ',"box":[' + im.box.join(",") + ']}');
    }
    o.push('],"exports":[');
    if (rep.exported) {
        var base2 = CTX.baseName || doc.name.replace(/\.[^.]+$/, "");
        o.push('{"artboard":0,"name":' + js(base2 + ext) + '}');
    }
    o.push('],"warnings":[');
    for (var w = 0; w < rep.warnings.length; w++) {
        if (w) o.push(",");
        o.push(js(rep.warnings[w]));
    }
    o.push('],"errors":[');
    for (var e2 = 0; e2 < rep.errors.length; e2++) {
        if (e2) o.push(",");
        o.push(js(rep.errors[e2]));
    }
    o.push("]}");
    return o.join("");
}

// ---------------------------------------------------------------- main
try {
    log("=== start mode=" + CTX.mode);
    /* Remember what the user already had open. If the target file is one of
       those documents we must NOT close it afterwards -- that would discard
       their unsaved edits. */
    var alreadyOpen = false;
    var openedByUs = false;
    var targetPath = "";
    if (CTX.openPath) {
        var f = new File(CTX.openPath);
        if (!f.exists) throw new Error("file not found: " + CTX.openPath);
        targetPath = f.fsName.toLowerCase();
        for (var di = 0; di < app.documents.length; di++) {
            try {
                if (app.documents[di].fullName && app.documents[di].fullName.fsName.toLowerCase() === targetPath) {
                    alreadyOpen = true;
                    app.activeDocument = app.documents[di];
                    break;
                }
            } catch (e) {}
        }
        if (!alreadyOpen) { app.open(f); openedByUs = true; }
    }
    if (app.documents.length === 0) throw new Error("no document open in Photoshop");
    var doc = app.activeDocument;

    var payload;
    if (CTX.mode === "probe") payload = doProbe();
    else payload = doApply();

    writeResult(payload);
    log("=== done");

    if (CTX.closeAfter && CTX.openPath && !alreadyOpen) {
        try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e) { log("close err: " + e); }
    } else if (alreadyOpen) {
        log("document was already open before this run -- left untouched on close");
    }
} catch (e) {
    var where = "";
    try { where = " @line " + e.line; } catch (e2) {}
    log("FATAL: " + e + where);
    if (CTX.closeAfter && openedByUs) {
        try { app.activeDocument.close(SaveOptions.DONOTSAVECHANGES); log("closed dirty doc after fatal"); } catch (e3) {}
    }
    writeResult('{"ok":false,"fatal":' + js(String(e) + where) + '}');
}
