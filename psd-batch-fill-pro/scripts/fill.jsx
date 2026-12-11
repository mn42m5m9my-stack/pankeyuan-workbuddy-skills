#target photoshop
/*
 * psd-batch-fill engine
 * Opens one PSD template, fills text layers + image placeholders per job,
 * exports JPG/PNG, then restores the template to its original state.
 * All Chinese text arrives via JSON; this file stays pure ASCII.
 * Paths with __XXX__ are replaced by the Python driver before running.
 */

app.displayDialogs = DialogModes.NO;

var CFG_PATH = "__CFG__";
var LOG_PATH = "__LOG__";
var RES_PATH = "__RES__";

var logFile = new File(LOG_PATH);
logFile.encoding = "UTF8";
logFile.open("w");
function log(m) { logFile.writeln(m); }

function jstr(s) {
    if (s === null || s === undefined) return '""';
    s = String(s);
    var out = '"';
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i);
        if (c === '"') out += '\\"';
        else if (c === '\\') out += '\\\\';
        else if (c === '\r') out += '\\r';
        else if (c === '\n') out += '\\n';
        else if (c === '\t') out += '\\t';
        else out += c;
    }
    return out + '"';
}

function readJson(path) {
    var f = new File(path);
    if (!f.exists) throw new Error("task file not found: " + path);
    f.encoding = "UTF8";
    f.open("r");
    var s = f.read();
    f.close();
    return eval("(" + s + ")");
}

function px(v) { return v.as ? v.as("px") : v; }
function r1(v) { return Math.round(v * 10) / 10; }

/* ---------- layer walk ---------- */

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

/* Photoshop auto-syncs a text layer's NAME with its contents, so once a price
   layer's text is changed its name changes too and a second name lookup fails.
   Remember each layer id on first successful lookup and fall back to it. */
var ID_MAP = {};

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

function boxSize(box) { return [box[2] - box[0], box[3] - box[1]]; }

/* ---------- background panels ---------- */

/* A text block is often designed to sit centred on a badge / bar / plate.
   Once its content changes width, anchoring the layer by its own left edge
   breaks that relationship: the number drifts off the arrow it belongs to.
   So remember, from the TEMPLATE state, which decorative block each text was
   centred on, and restore that centring after every refill. */
var PANELS = [];

function collectPanels(doc, canvas) {
    var area = canvas.w * canvas.h;
    eachLayer(doc, function (l) {
        var k;
        try { k = l.kind; } catch (e) { return; }
        /* the badge behind a number is usually a shape, and PS shape layers
           come in three flavours: solid, gradient and pattern fill */
        if (k !== LayerKind.SOLIDFILL && k !== LayerKind.GRADIENTFILL &&
            k !== LayerKind.PATTERNFILL && k !== LayerKind.NORMAL) return;
        if (!l.visible) return;
        var b = layerBox(l);
        var w = b[2] - b[0], h = b[3] - b[1];
        if (w < 24 || h < 12) return;
        if (w * h > area * 0.85) return;
        PANELS.push({ id: l.id, name: l.name, box: b, area: w * h });
        log("  panel candidate " + l.name + " " + Math.round(w) + "x" + Math.round(h));
    }, "");
}

/* The panel only counts when the template already had the text centred on it
   horizontally, which is the designer's stated intent. Anything else (a label
   pinned to the left of a large card) must keep its own anchor. */
function pickPanel(box, canvas) {
    var tw = box[2] - box[0], th = box[3] - box[1];
    if (tw <= 0 || th <= 0) return null;
    var cx = (box[0] + box[2]) / 2;
    var best = null, bestArea = 0;
    for (var i = 0; i < PANELS.length; i++) {
        var P = PANELS[i], pb = P.box;
        if ((pb[2] - pb[0]) < tw * 1.02) continue;
        var ox = Math.min(box[2], pb[2]) - Math.max(box[0], pb[0]);
        var oy = Math.min(box[3], pb[3]) - Math.max(box[1], pb[1]);
        if (ox <= 0 || oy <= 0) continue;
        if (ox * oy < tw * th * 0.55) continue;
        if (Math.abs((pb[0] + pb[2]) / 2 - cx) > canvas.w * 0.03) continue;
        if (best === null || P.area < bestArea) { best = P; bestArea = P.area; }
    }
    return best;
}

/* Keep the offset the designer chose between text and badge, not the absolute
   coordinates: when the number shrinks it must stay optically centred in the
   plate instead of sliding up against its top edge. */
function centerOnPanel(layer, panel, b0) {
    var b = layerBox(layer);
    var pcx = (panel.box[0] + panel.box[2]) / 2;
    var pcy = (panel.box[1] + panel.box[3]) / 2;
    var offX = (b0[0] + b0[2]) / 2 - pcx;
    var offY = (b0[1] + b0[3]) / 2 - pcy;
    var dx = (pcx + offX) - (b[0] + b[2]) / 2;
    var dy = (pcy + offY) - (b[1] + b[3]) / 2;
    translateBy(layer, dx, dy);
    return layerBox(layer);
}

/* ---------- text ---------- */

function translateBy(layer, dx, dy) {
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) layer.translate(dx, dy);
}

/* Where should a text block sit after its width changed?
   A layer can be left-justified and still be positioned dead centre, so
   compare the ORIGINAL box centre with the canvas centre instead of trusting
   the justification flag. Explicit opt.align wins. */
function resolveAnchor(box, canvasW, opt) {
    if (opt && opt.align && opt.align !== "auto") return opt.align;
    if (!canvasW) return "left";
    var cx = (box[0] + box[2]) / 2;
    if (Math.abs(cx - canvasW / 2) <= canvasW * 0.03) return "center";
    return "left";
}

function alignLayer(layer, boxBefore, mode) {
    var b = layerBox(layer);
    var dx = 0;
    if (mode === "center") dx = (boxBefore[0] + boxBefore[2]) / 2 - (b[0] + b[2]) / 2;
    else if (mode === "right") dx = boxBefore[2] - b[2];
    else dx = boxBefore[0] - b[0];
    var dy = boxBefore[1] - b[1];
    translateBy(layer, dx, dy);
    return layerBox(layer);
}

/* Break text so every line fits maxW at the CURRENT point size.

   Measures real rendered width by binary search instead of counting
   characters: Chinese, Latin and digits have wildly different widths, and the
   template's font may not even be installed here. Also refuses to cut inside
   a number or a latin word, so "138" never becomes "1" + "38".

   Used by texts[].fit = "wrap": long copy gets extra lines instead of a
   smaller point size, which is what keeps a batch of titles looking uniform. */
/* Characters a line may comfortably break after: space, ascii punctuation,
   and CJK comma / full stop / enumeration comma / semicolon / colon /
   exclamation / question / middle dot. Written as escapes on purpose -
   ExtendScript reads this file with the system code page, so the file has
   to stay pure ASCII. */
var BRK = " ,.;:!?/\u00B7\u3002\u3001\uFF0C\uFF1B\uFF1A\uFF01\uFF1F";

function layerW(layer) {
    var b = layerBox(layer);
    return b[2] - b[0];
}

function wrapByWidth(layer, text, maxW) {
    if (!(maxW > 4)) return String(text);
    var ti = layer.textItem;
    var raw = String(text).replace(/\r\n?/g, "\n");
    var out = [];
    var paras = raw.split("\n");
    for (var pi = 0; pi < paras.length; pi++) {
        var para = paras[pi];
        if (para === "") { out.push(""); continue; }
        ti.contents = para;
        if (layerW(layer) <= maxW + 0.5) { out.push(para); continue; }

        /* Count how many lines this paragraph needs, then aim for EQUAL
           widths instead of filling the first line to the brim. Filling to
           the brim looks unbalanced and tends to cut a word in half right at
           the end of line one. */
        var total = layerW(layer);
        var lines = Math.ceil(total / maxW);
        if (lines > 8) lines = 8;
        var rest = para;
        for (var li = 0; li < lines - 1 && rest.length > 1; li++) {
            ti.contents = rest;
            var restW = layerW(layer);
            var target = restW / (lines - li);

            var lo = 1, hi = rest.length - 1, best = 1, bestDiff = 1e9;
            while (lo <= hi) {
                var mid = Math.floor((lo + hi) / 2);
                ti.contents = rest.substring(0, mid);
                var w = layerW(layer);
                var diff = w > target ? (w - target) : (target - w);
                if (diff < bestDiff) { bestDiff = diff; best = mid; }
                if (w < target) lo = mid + 1; else hi = mid - 1;
            }
            var cut = best;

            /* never split a number or a latin word in half */
            var g = 0;
            while (cut < rest.length && cut > 1 && g < 12 &&
                   /[0-9A-Za-z]/.test(rest.charAt(cut - 1)) &&
                   /[0-9A-Za-z]/.test(rest.charAt(cut))) {
                cut++; g++;
            }
            /* if a space or punctuation sits within 3 chars, break there
               instead - as long as the line stays reasonably long */
            var alt = cut, q = 0;
            while (alt > 2 && q < 3) {
                if (BRK.indexOf(rest.charAt(alt - 1)) >= 0) {
                    ti.contents = rest.substring(0, alt);
                    if (layerW(layer) >= target * 0.7) cut = alt;
                    break;
                }
                alt--; q++;
            }
            /* hard guarantee: the line must fit */
            while (cut > 1) {
                ti.contents = rest.substring(0, cut);
                if (layerW(layer) <= maxW + 0.5) break;
                cut--;
            }
            out.push(rest.substring(0, cut));
            rest = rest.substring(cut);
        }
        if (rest) out.push(rest);
    }
    return out.join("\n");
}

function fillText(layer, value, opt, ctx) {
    var ti = layer.textItem;
    /* designers lock type layers all the time; a locked layer throws on resize
       and the whole frame would be reported as failed */
    try { if (layer.allLocked) layer.allLocked = false; } catch (e) {}
    try { if (layer.positionLocked) layer.positionLocked = false; } catch (e) {}
    var b0 = layerBox(layer);
    var beforeSize = ti.size.as("px");
    var panel = (opt && opt.panel === false) ? null : pickPanel(b0, ctx);
    var mode = panel ? "panel" : resolveAnchor(b0, ctx ? ctx.w : 0, opt);

    /* a centred block must centre every line, not just the bounding box */
    if (mode === "center" && String(value).indexOf("\n") >= 0) {
        try { ti.justification = Justification.CENTER; } catch (e) {}
    }
    /* Excel cells pasted from web/mail carry CRLF; PS treats a bare CR as the
       line break, so CRLF would leave an empty line between every row */
    ti.contents = String(value).replace(/\r\n?/g, "\n").replace(/\n/g, "\r");

    var fit = (opt && opt.overflow) ? opt.overflow : "shrink";
    var maxW = (opt && opt.maxWidth) ? opt.maxWidth : 0;
    if (!maxW && fit !== "push") {
        /* inside a badge the badge width is the real limit, not the old text */
        maxW = panel ? (panel.box[2] - panel.box[0]) * 0.82 : (b0[2] - b0[0]);
        /* a centred block that wraps to two lines may grow sideways: the
           template only shows one line, so its original width is too strict */
        if (!panel && mode !== "left" && String(value).indexOf("\n") >= 0) maxW = maxW * 1.3;
        if (ctx && maxW > ctx.w * 0.94) maxW = ctx.w * 0.94;
    }
    /* fit: "wrap" keeps the template point size and spends extra lines instead
       of shrinking; a shrunk long title next to a full-size short one reads as
       two different products on the shelf */
    if (opt && String(opt.fit || "") === "wrap" && maxW > 0) {
        var wrapped = wrapByWidth(layer, String(value), maxW);
        if (wrapped !== String(value)) {
            ti.contents = wrapped.replace(/\r\n?/g, "\n").replace(/\n/g, "\r");
            if (mode === "center") {
                try { ti.justification = Justification.CENTER; } catch (e2) {}
            }
            log("  wrap [" + (opt.layer || "") + "] -> " + wrapped.split("\n").length + " lines");
        }
    }

    var maxH = (opt && opt.maxHeight) ? opt.maxHeight : 0;
    var minRatio = (opt && opt.minRatio) ? opt.minRatio : 0.35;
    var rounds = 0;
    var fixedRatio = (opt && opt.fixedRatio) ? opt.fixedRatio : 0;

    if (fixedRatio > 0) {
        /* Uniform type scale for a whole batch: skip the width-driven
           shrink loop, so long and short titles land on the same size.
           Long copy must be pre-wrapped on the Python side. */
        if (fixedRatio < 0.995) {
            layer.resize(fixedRatio * 100, fixedRatio * 100, AnchorPosition.TOPLEFT);
            rounds++;
        }
    } else {
    for (var pass = 0; pass < 8; pass++) {
        var b = layerBox(layer);
        var w = b[2] - b[0];
        var h = b[3] - b[1];
        var shrink = 1;
        if (maxW > 0 && w > maxW + 0.5) shrink = Math.min(shrink, maxW / w);
        if (maxH > 0 && h > maxH + 0.5) shrink = Math.min(shrink, maxH / h);
        if (shrink >= 0.995) break;
        var ratio = Math.max(shrink * 0.985, minRatio);
        if (ratio >= 0.995) break;
        layer.resize(ratio * 100, ratio * 100, AnchorPosition.TOPLEFT);
        rounds++;
    }
    }

    var bf = panel ? centerOnPanel(layer, panel, b0) : alignLayer(layer, b0, mode);

    /* anchorBottom: a title that gained a second line grows UPWARD, keeping the
       bottom edge where the template put it. Growing downward is what squeezes
       the subtitle or the product shot underneath it. */
    if (opt && opt.anchorBottom) {
        var bb2 = layerBox(layer);
        var grew = (bb2[3] - bb2[1]) - (b0[3] - b0[1]);
        if (grew > 0.5) {
            layer.translate(0, -grew);
            log("  grew up " + Math.round(grew) + "px to keep bottom edge");
        }
    }
    return {
        sizeBefore: r1(beforeSize),
        sizeAfter: r1(ti.size.as("px")),
        w: Math.round(bf[2] - bf[0]),
        h: Math.round(bf[3] - bf[1]),
        box: [Math.round(bf[0]), Math.round(bf[1]), Math.round(bf[2]), Math.round(bf[3])],
        origBox: [Math.round(b0[0]), Math.round(b0[1]), Math.round(b0[2]), Math.round(b0[3])],
        anchor: mode,
        panel: panel ? panel.name : "",
        anchorX: (mode === "left") ? Math.round(bf[0]) : ((mode === "right") ? Math.round(bf[2]) : Math.round((bf[0] + bf[2]) / 2)),
        anchorY: Math.round(bf[1]),
        rounds: rounds
    };
}

/* ---------- horizontal flow ---------- */

/* A price row is a chain: [price] gap [divider] the rest. When the price gets
   wider the divider and everything after it slide right; only when the row
   runs out of room does the price itself shrink. */
function applyPush(doc, rule, ctx, moved) {
    var anchor = findLayer(doc, rule.text);
    if (!anchor) return { warn: "no layer: " + rule.text };
    var divider = rule.divider ? findLayer(doc, rule.divider) : null;
    var gap = (rule.gap === undefined) ? 24 : rule.gap;
    var maxPull = (rule.maxPull === undefined) ? 0 : rule.maxPull;
    var limit = rule.limit || (ctx ? ctx.w : 0);
    if (rule.limitFrom) {
        var lf = findLayer(doc, rule.limitFrom);
        if (lf) limit = layerBox(lf)[0] - (rule.limitFromGap === undefined ? 12 : rule.limitFromGap);
    }

    var ab = layerBox(anchor);
    var db = divider ? layerBox(divider) : null;
    var refX = db ? db[0] : ab[2];
    var need = (ab[2] + gap) - refX;
    if (need < -maxPull) need = -maxPull;

    var follow = rule.followers || [];
    var maxRight = 0;
    for (var i = 0; i < follow.length; i++) {
        var f = findLayer(doc, follow[i]);
        if (f) maxRight = Math.max(maxRight, layerBox(f)[2]);
    }
    if (db) maxRight = Math.max(maxRight, db[2]);

    var allowed = (maxRight > 0 && limit > 0) ? (limit - maxRight) : need;
    var shrunk = 1;

    /* Photoshop rounds a text layer's point size when it is scaled, so one
       pass never lands exactly on the target width. Repeat until it fits. */
    for (var sk = 0; sk < 4 && need > allowed + 0.5; sk++) {
        var sb = layerBox(anchor);
        var cur = sb[2] - sb[0];
        var room = (refX + allowed - gap) - sb[0];
        if (room <= 10 || cur <= 10) break;
        var r = (room / cur) * 0.995;
        if (r >= 0.999) break;
        anchor.resize(r * 100, r * 100, AnchorPosition.TOPLEFT);
        shrunk = Math.round(shrunk * r * 1000) / 1000;
        var nb = layerBox(anchor);
        need = (nb[2] + gap) - refX;
    }

    var shift = Math.min(need, allowed);
    if (Math.abs(shift) > 0.5) {
        if (divider) { divider.translate(shift, 0); moved.push({ name: rule.divider, id: 0, dx: shift, dy: 0 }); }
        for (var j = 0; j < follow.length; j++) {
            var g = findLayer(doc, follow[j]);
            if (g) { g.translate(shift, 0); moved.push({ name: follow[j], id: 0, dx: shift, dy: 0 }); }
        }
    }
    return { shift: Math.round(shift * 10) / 10, needed: Math.round(need * 10) / 10, shrunk: shrunk };
}

/* put a text layer back to its template state: content + size + position */
function restoreText(layer, snap) {
    layer.textItem.contents = snap.contents;
    try { layer.name = snap.name; } catch (e) {}
    /* Restore the original WIDTH, but as a closed loop. layer.resize() rounds
       the text size on every pass, so a single ratio leaves 1-2px behind; over
       many frames that error shows up as a font size that drifts between
       frames. Note textItem.size does NOT change when a text layer is resized,
       so it cannot be used to restore the size. */
    var targetW = snap.box[2] - snap.box[0];
    for (var k = 0; k < 5; k++) {
        var bk = layerBox(layer);
        var wk = bk[2] - bk[0];
        if (wk <= 0.5 || targetW <= 0.5) break;
        var rk = targetW / wk;
        if (Math.abs(rk - 1) <= 0.002) break;
        layer.resize(rk * 100, rk * 100, AnchorPosition.TOPLEFT);
    }
    var b2 = layerBox(layer);
    var dx = snap.box[0] - b2[0];
    var dy = snap.box[1] - b2[1];
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) layer.translate(dx, dy);
}

/* ---------- layout self-healing ---------- */

/* Re-place a text layer on the anchor decided when it was filled. Used after
   any corrective resize, so shrinking never breaks the centring we set up. */
function reanchor(layer, info) {
    var b = layerBox(layer);
    var dx;
    if (info.anchor === "left") dx = info.anchorX - b[0];
    else if (info.anchor === "right") dx = info.anchorX - b[2];
    else dx = info.anchorX - (b[0] + b[2]) / 2;
    var dy = info.anchorY - b[1];
    translateBy(layer, dx, dy);
    return layerBox(layer);
}

/* Two filled blocks that grew into each other. Shrink the pair along whichever
   axis needs the smaller cut, then put them back on their anchors. Images are
   never resized here - only the text side gives way. */
function resolveCollisions(live, ctx, gap, rounds) {
    var log2 = [];
    for (var pass = 0; pass < rounds; pass++) {
        var worst = null;
        for (var i = 0; i < live.length; i++) {
            for (var j = i + 1; j < live.length; j++) {
                var A = live[i], B = live[j];
                if (A.isImage && B.isImage) continue;
                var ab = layerBox(A.layer), bb = layerBox(B.layer);
                var ox = Math.min(ab[2], bb[2]) - Math.max(ab[0], bb[0]) + gap;
                var oy = Math.min(ab[3], bb[3]) - Math.max(ab[1], bb[1]) + gap;
                if (ox <= 0 || oy <= 0) continue;
                var area = ox * oy;
                if (!worst || area > worst.area) worst = { a: A, b: B, ox: ox, oy: oy, area: area };
            }
        }
        if (!worst) break;

        var A = worst.a, B = worst.b;
        var ab = layerBox(A.layer), bb = layerBox(B.layer);
        var fx = (ab[2] - ab[0]) + (bb[2] - bb[0]);
        var fy = (ab[3] - ab[1]) + (bb[3] - bb[1]);
        var rx = (fx > worst.ox) ? (fx - worst.ox) / fx : 0.6;
        var ry = (fy > worst.oy) ? (fy - worst.oy) / fy : 0.6;
        var r = Math.max(rx, ry);
        if (r > 0.985) r = 0.985;
        if (r < 0.55) r = 0.55;

        if (!A.isImage) { A.layer.resize(r * 100, r * 100, AnchorPosition.MIDDLECENTER); reanchor(A.layer, A.info); }
        if (!B.isImage) { B.layer.resize(r * 100, r * 100, AnchorPosition.MIDDLECENTER); reanchor(B.layer, B.info); }
        log2.push(Math.round(r * 100) + "% between " + A.name + " / " + B.name);
        log("  heal: shrink to " + Math.round(r * 100) + "% for " + A.name + " x " + B.name);
    }
    return log2;
}

/* Nothing may leave the canvas. Pull it back; centring is less important than
   losing a digit off the edge. */
function clampInside(layer, ctx, pad) {
    var b = layerBox(layer);
    var dx = 0, dy = 0;
    if (b[0] < pad) dx = pad - b[0];
    else if (b[2] > ctx.w - pad) dx = (ctx.w - pad) - b[2];
    if (b[1] < pad) dy = pad - b[1];
    else if (b[3] > ctx.h - pad) dy = (ctx.h - pad) - b[3];
    if (dx || dy) translateBy(layer, dx, dy);
    return (dx || dy) ? true : false;
}

/* ---------- image ---------- */

function placeImage(doc, imgPath) {
    var desc = new ActionDescriptor();
    desc.putPath(charIDToTypeID("null"), new File(imgPath));
    desc.putEnumerated(charIDToTypeID("FTcs"), charIDToTypeID("QCSt"), charIDToTypeID("Qcsa"));
    executeAction(charIDToTypeID("Plc "), desc, DialogModes.NO);
    return doc.activeLayer;
}

function addRectMask(doc, box) {
    doc.selection.select([
        [box[0], box[1]],
        [box[2], box[1]],
        [box[2], box[3]],
        [box[0], box[3]]
    ]);
    var d = new ActionDescriptor();
    d.putClass(charIDToTypeID("Nw  "), charIDToTypeID("Chnl"));
    var r = new ActionReference();
    r.putEnumerated(charIDToTypeID("Chnl"), charIDToTypeID("Chnl"), charIDToTypeID("Msk "));
    d.putReference(charIDToTypeID("At  "), r);
    d.putEnumerated(charIDToTypeID("Usng"), charIDToTypeID("UsrM"), charIDToTypeID("RvlS"));
    executeAction(charIDToTypeID("Mk  "), d, DialogModes.NO);
    doc.selection.deselect();
}

/* Text must not run into the product shot below it. The photo keeps its
   bottom edge (it stands on the stage), so the frame is trimmed from the top
   and the source is anchored bottom-up, which crops background instead of
   slicing the product itself. */
function gapAboveImage(box, texts, gap, minKeep) {
    var top = box[1], by = "";
    for (var i = 0; i < texts.length; i++) {
        var tb = texts[i].box;
        var ox = Math.min(box[2], tb[2]) - Math.max(box[0], tb[0]);
        var own = Math.min(box[2] - box[0], tb[2] - tb[0]);
        if (ox <= 2 || own <= 0 || ox / own < 0.2) continue;
        if (tb[3] > box[3]) continue;
        var want = tb[3] + gap;
        if (want > top + 0.5) { top = want; by = texts[i].layer; }
    }
    if (top <= box[1] + 0.5) return { box: box, moved: 0, by: "" };
    var h = box[3] - box[1];
    var maxTop = box[3] - h * minKeep;
    if (top > maxTop) top = maxTop;
    return { box: [box[0], top, box[2], box[3]], moved: Math.round((top - box[1]) * 10) / 10, by: by };
}

function fitLayerInto(layer, box, mode, vAlign) {
    var sz = boxSize(box);
    var bw = sz[0], bh = sz[1];
    var b = layerBox(layer);
    var iw = b[2] - b[0], ih = b[3] - b[1];
    if (iw <= 0 || ih <= 0) return null;

    var scale = (mode === "contain") ? Math.min(bw / iw, bh / ih) : Math.max(bw / iw, bh / ih);
    if (Math.abs(scale - 1) > 0.001) {
        layer.resize(scale * 100, scale * 100, AnchorPosition.MIDDLECENTER);
    }
    var nb = layerBox(layer);
    var dx = (box[0] + box[2]) / 2 - (nb[0] + nb[2]) / 2;
    var dy = (box[1] + box[3]) / 2 - (nb[1] + nb[3]) / 2;
    if (vAlign === "bottom") dy = box[3] - nb[3];
    else if (vAlign === "top") dy = box[1] - nb[1];
    if (Math.abs(dx) > 0.01 || Math.abs(dy) > 0.01) layer.translate(dx, dy);
    return scale;
}

/* ---------- export ---------- */

function saveOut(doc, outPath, cfg, format) {
    var f = new File(outPath);
    var folder = f.parent;
    if (!folder.exists) folder.create();

    /* exportDocument does NOT flatten the working doc, unlike saveAs.
       saveAs to JPEG destroys layers and every later job would export
       the first job's pixels. */
    var opts = new ExportOptionsSaveForWeb();
    opts.optimized = true;
    opts.embedColorProfile = true;
    opts.includeProfile = true;
    format = String(format || cfg.format || "jpg").toLowerCase();
    if (format === "png") {
        opts.format = SaveDocumentType.PNG;
        opts.PNG8 = false;
        opts.transparency = true;
    } else {
        var q = cfg.quality || 10;
        opts.format = SaveDocumentType.JPEG;
        opts.quality = (q <= 12) ? Math.round(q / 12 * 100) : q;
        opts.blur = 0;
    }
    doc.exportDocument(f, ExportType.SAVEFORWEB, opts);
    return f.exists;
}

/* load one template: open, snapshot text layers, collect panels.
   Used per-job so a multi-template run can switch source files. */
function loadTemplate(path) {
    var t = new File(path);
    if (!t.exists) throw new Error("template missing: " + path);
    var d = app.open(t);
    var c = { w: Math.round(px(d.width)), h: Math.round(px(d.height)) };
    PANELS = [];
    collectPanels(d, c);
    var s = {};
    eachLayer(d, function (l) {
        if (l.kind === LayerKind.TEXT) {
            s[l.name] = {
                name: l.name,
                id: l.id,
                contents: l.textItem.contents,
                size: l.textItem.size.as("px"),
                box: [Math.round(px(l.bounds[0])), Math.round(px(l.bounds[1])),
                      Math.round(px(l.bounds[2])), Math.round(px(l.bounds[3]))]
            };
        }
    });
    log("loaded " + path + " " + c.w + "x" + c.h + " panels=" + PANELS.length);
    return { doc: d, ctx: c, snap: s };
}

/* ---------- main ---------- */

var res = { ok: 0, fail: 0, jobs: [], errors: [], meta: null };

try {
    var cfg = readJson(CFG_PATH);
    log("jobs " + cfg.jobs.length + " template " +
        (cfg.jobs.length ? cfg.jobs[0].template : cfg.template));

    /* font preflight: a missing font is silently substituted by Photoshop and
       every measurement downstream shifts, so it must be surfaced loudly */
    var FONTS_OK = {}, MISSING_FONTS = {};
    try {
        for (var fi = 0; fi < app.fonts.length; fi++) {
            FONTS_OK[String(app.fonts[fi].postScriptName).toLowerCase()] = true;
        }
    } catch (e) { log("font list unavailable: " + e.message); }

    /* each job may point at its own template; open lazily and reuse while the
       path is unchanged, so a multi-template run only re-opens on switch */
    var doc = null, ctx = null, snap = null, curTpl = "";
    function ensureTemplate(path) {
        if (doc && path === curTpl) return;
        if (doc) { try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e) { log("close fail: " + e.message); } }
        var loaded = loadTemplate(path);
        doc = loaded.doc; ctx = loaded.ctx; snap = loaded.snap; curTpl = path;
        eachLayer(doc, function (l) {
            if (l.kind !== LayerKind.TEXT) return;
            var f = "";
            try { f = String(l.textItem.font); } catch (e2) { return; }
            if (!f) return;
            if (!FONTS_OK[f.toLowerCase()]) MISSING_FONTS[f] = true;
        });
        for (var mf in MISSING_FONTS) log("MISSING FONT: " + mf);
    }
    ensureTemplate((cfg.jobs.length && cfg.jobs[0].template) || cfg.template);
    res.meta = { w: ctx.w, h: ctx.h, panels: PANELS.length, missingFonts: [] };

    for (var ji = 0; ji < cfg.jobs.length; ji++) {
        var job = cfg.jobs[ji];
        ensureTemplate(job.template || cfg.template);
        var jr = { id: job.id, out: "", texts: [], images: [], warnings: [], variants: [] };
        var tempLayers = [];
        var touched = [];
        var moved = [];
        var live = [];

        try {
            if (job.texts) {
                for (var ti = 0; ti < job.texts.length; ti++) {
                    var t = job.texts[ti];
                    var layer = findLayer(doc, t.layer);
                    if (!layer) { jr.warnings.push("no text layer: " + t.layer); continue; }
                    var info = fillText(layer, t.value, t, ctx);
                    info.layer = t.layer;
                    info.value = t.value;
                    jr.texts.push(info);
                    live.push({ layer: layer, info: info, name: t.layer, isImage: false });
                    touched.push(t.layer);
                    log("  text [" + t.layer + "] size " + info.sizeBefore + "->" + info.sizeAfter + " w=" + info.w);
                }
            }

            var rules = job.push || cfg.push || [];
            for (var pi = 0; pi < rules.length; pi++) {
                var pr = applyPush(doc, rules[pi], ctx, moved);
                if (pr.warn) jr.warnings.push(pr.warn);
                else {
                    jr.warnings.push("push " + rules[pi].text + ": shift=" + pr.shift + " shrunk=" + pr.shrunk);
                    log("  push shift=" + pr.shift + " needed=" + pr.needed + " shrunk=" + pr.shrunk);
                }
            }

            if (job.images) {
                for (var ii = 0; ii < job.images.length; ii++) {
                    var im = job.images[ii];
                    var target = findLayer(doc, im.layer);
                    if (!target) { jr.warnings.push("no image layer: " + im.layer); continue; }
                    var tb = layerBox(target);
                    var box = (im.box && im.box.length === 4) ? im.box.slice(0) : tb.slice(0);
                    if (im.clamp !== false) {
                        box = [Math.max(box[0], tb[0]), Math.max(box[1], tb[1]),
                               Math.min(box[2], tb[2]), Math.min(box[3], tb[3])];
                    }
                    if (box[2] - box[0] < 4 || box[3] - box[1] < 4) {
                        jr.warnings.push("empty image box: " + im.layer);
                        continue;
                    }
                    /* keep the product shot clear of the text above it */
                    var gapWant = (im.gap === undefined)
                        ? ((cfg.imageGap === undefined) ? 14 : cfg.imageGap) : im.gap;
                    /* fit=wrap titles take extra lines, so the image has to
                       give up more room; the driver lowers imageMinKeep to 0.45
                       when it sees any wrap layer in this batch */
                    var minKeep = (im.minKeep === undefined)
                        ? ((cfg.imageMinKeep === undefined) ? 0.62 : cfg.imageMinKeep)
                        : im.minKeep;
                    var gr = gapAboveImage(box, jr.texts, gapWant, minKeep);
                    var vAlign = im.vAlign || "center";
                    if (gr.moved > 0.5) {
                        box = gr.box;
                        vAlign = "bottom";
                        jr.warnings.push("image pushed down " + gr.moved + "px to clear " + gr.by);
                        log("  image gap: top " + Math.round(box[1]) + " (" + gr.moved + "px down)");
                    }

                    var imgFile = new File(im.path);
                    if (!imgFile.exists) { jr.warnings.push("image missing: " + im.path); continue; }
                    /* Excel drawing anchors often carry EMF/WMF (vector pastes);
                       PS cannot place them through Plc and the job would fail */
                    var extM = String(im.path).toLowerCase().match(/\.([a-z0-9]+)$/);
                    var badExt = { emf: 1, wmf: 1, heic: 1, avif: 1 };
                    if (extM && badExt[extM[1]]) {
                        jr.warnings.push("unsupported image format ." + extM[1] + ": " + im.path);
                    }

                    try { if (target.allLocked) target.allLocked = false; } catch (e) {}
                    try { if (target.positionLocked) target.positionLocked = false; } catch (e) {}
                    if (im.hide) {
                        for (var hi = 0; hi < im.hide.length; hi++) {
                            var hl = findLayer(doc, im.hide[hi]);
                            if (hl) hl.visible = false;
                        }
                    }
                    target.visible = false;

                    var nl = placeImage(doc, im.path);
                    try { nl.name = "FILL_" + im.layer; } catch (e) {}
                    try { nl.move(target, ElementPlacement.PLACEBEFORE); } catch (e) { log("  move fail: " + e.message); }
                    var sc = fitLayerInto(nl, box, im.mode || "cover", vAlign);
                    if (im.mask !== false) addRectMask(doc, box);
                    tempLayers.push(nl);
                    live.push({ layer: nl, info: null, name: im.layer, isImage: true });
                    jr.images.push({ layer: im.layer, mode: im.mode || "cover", box: box,
                                     vAlign: vAlign,
                                     scale: sc ? Math.round(sc * 1000) / 1000 : null });
                    log("  image [" + im.layer + "] scale=" + (sc ? Math.round(sc * 1000) / 1000 : "n/a"));
                }
            }

            /* heal before auditing: shrink whatever grew into its neighbour,
               then drag anything that still hangs off the canvas back inside */
            if (job.heal !== false && live.length > 1) {
                var healed = resolveCollisions(live, ctx, 8, 3);
                for (var hi2 = 0; hi2 < healed.length; hi2++) jr.warnings.push("healed: " + healed[hi2]);
                for (var li = 0; li < live.length; li++) {
                    if (live[li].isImage) continue;
                    if (clampInside(live[li].layer, ctx, 2)) {
                        jr.warnings.push("clamped inside canvas: " + live[li].name);
                    }
                }
                for (var ui = 0; ui < jr.texts.length; ui++) {
                    var li2 = null;
                    for (var uj = 0; uj < live.length; uj++) {
                        if (live[uj].name === jr.texts[ui].layer && !live[uj].isImage) li2 = live[uj];
                    }
                    if (li2) {
                        var nb2 = layerBox(li2.layer);
                        jr.texts[ui].box = [Math.round(nb2[0]), Math.round(nb2[1]), Math.round(nb2[2]), Math.round(nb2[3])];
                        jr.texts[ui].w = Math.round(nb2[2] - nb2[0]);
                        jr.texts[ui].h = Math.round(nb2[3] - nb2[1]);
                    }
                }
            }

            /* layout audit: catch blocks that collide or leave the canvas */
            if (job.check !== false) {
                var boxes = [];
                for (var b1 = 0; b1 < jr.texts.length; b1++) boxes.push({ n: jr.texts[b1].layer, b: jr.texts[b1].box });
                for (var b2 = 0; b2 < jr.images.length; b2++) boxes.push({ n: jr.images[b2].layer, b: jr.images[b2].box });
                for (var p1 = 0; p1 < boxes.length; p1++) {
                    for (var p2 = p1 + 1; p2 < boxes.length; p2++) {
                        var A = boxes[p1].b, B = boxes[p2].b;
                        var ox = Math.min(A[2], B[2]) - Math.max(A[0], B[0]);
                        var oy = Math.min(A[3], B[3]) - Math.max(A[1], B[1]);
                        if (ox <= 4 || oy <= 4) continue;
                        var aA = (A[2] - A[0]) * (A[3] - A[1]), aB = (B[2] - B[0]) * (B[3] - B[1]);
                        var inter = ox * oy;
                        var small = Math.min(aA, aB);
                        if (small > 0 && inter / small > 0.85) continue;  // nested on purpose
                        jr.warnings.push("overlap: " + boxes[p1].n + " x " + boxes[p2].n +
                                         " (" + Math.round(ox) + "x" + Math.round(oy) + ")");
                    }
                }
                for (var p3 = 0; p3 < boxes.length; p3++) {
                    var bb = boxes[p3].b;
                    if (bb[0] < -1 || bb[2] > ctx.w + 1 || bb[3] > ctx.h + 1) {
                        jr.warnings.push("outside canvas: " + boxes[p3].n);
                    }
                }
            }

            var outPath = cfg.outDir + "/" + job.outName;
            var wrote = saveOut(doc, outPath, cfg, job.format);
            jr.out = outPath;
            jr.written = wrote;
            if (wrote) { res.ok++; log("OK " + job.id + " -> " + job.outName); }
            else { res.fail++; jr.warnings.push("export failed"); log("EXPORT FAIL " + job.id); }

            /* extra exports: other formats at canvas size + derived sizes.
               Each is exported from the filled doc; sizes duplicate first so the
               working doc is never left resized for the next job. */
            if (job.exports && job.exports.length) {
                var baseOut = cfg.outDir + "/" + (job.subdir ? job.subdir + "/" : "");
                for (var ei = 0; ei < job.exports.length; ei++) {
                    var ex = job.exports[ei];
                    var p = baseOut + ex.outName;
                    var rec = { out: p, format: ex.format, written: false };
                    try {
                        if (ex.w) {
                            var dup = doc.duplicate("export");
                            var vh = Math.round(ex.w * ctx.h / ctx.w);
                            dup.resizeImage(UnitValue(ex.w, "px"), UnitValue(vh, "px"),
                                            dup.resolution, ResampleMethod.BICUBIC);
                            rec.written = saveOut(dup, p, cfg, ex.format);
                            rec.w = ex.w;
                            rec.h = vh;
                            dup.close(SaveOptions.DONOTSAVECHANGES);
                            app.activeDocument = doc;
                        } else {
                            rec.written = saveOut(doc, p, cfg, ex.format);
                            rec.w = ctx.w;
                            rec.h = ctx.h;
                        }
                        log("  export " + ex.outName + (rec.written ? " ok" : " FAIL"));
                    } catch (ev) {
                        rec.error = ev.message;
                        jr.warnings.push("export " + ex.outName + " failed: " + ev.message);
                        log("  export FAIL " + ex.outName + " " + ev.message);
                        try {
                            for (var di = app.documents.length - 1; di >= 0; di--) {
                                if (app.documents[di] !== doc) {
                                    app.documents[di].close(SaveOptions.DONOTSAVECHANGES);
                                }
                            }
                        } catch (e2) {}
                        try { app.activeDocument = doc; } catch (e3) {}
                    }
                    jr.variants.push(rec);
                }
            }

        } catch (e) {
            jr.warnings.push("ERROR line " + e.line + ": " + e.message);
            res.fail++;
            res.errors.push(job.id + " line " + e.line + ": " + e.message);
            log("FAIL " + job.id + " line " + e.line + ": " + e.message);
        }

        // undo layout shifts on layers that are not part of job.texts
        for (var mi = 0; mi < moved.length; mi++) {
            var mv = moved[mi];
            var isText = false;
            for (var ti2 = 0; ti2 < touched.length; ti2++) if (touched[ti2] === mv.name) isText = true;
            if (isText) continue;
            var ml = findLayer(doc, mv.name);
            if (ml) { try { ml.translate(-mv.dx, -mv.dy); } catch (e) {} }
        }

        // cleanup temp layers, restore visibility
        for (var k = 0; k < tempLayers.length; k++) {
            try { tempLayers[k].remove(); } catch (e) { log("  cleanup fail: " + e.message); }
        }
        if (job.images) {
            for (var r2 = 0; r2 < job.images.length; r2++) {
                var tl = findLayer(doc, job.images[r2].layer);
                if (tl) tl.visible = true;
                if (job.images[r2].hide) {
                    for (var h2 = 0; h2 < job.images[r2].hide.length; h2++) {
                        var hl2 = findLayer(doc, job.images[r2].hide[h2]);
                        if (hl2) hl2.visible = true;
                    }
                }
            }
        }
        // restore text contents + size so the next job starts from template
        for (var tk = 0; tk < touched.length; tk++) {
            var s3 = snap[touched[tk]];
            var l3 = findLayer(doc, touched[tk]);
            if (!l3 && s3) l3 = layerById(doc, s3.id);
            if (l3 && s3) {
                try { restoreText(l3, s3); } catch (e) { log("  restore fail: " + e.message); }
            }
        }
        res.jobs.push(jr);
    }

    for (var mf2 in MISSING_FONTS) res.meta.missingFonts.push(mf2);
    try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e) { log("close fail: " + e.message); }
} catch (e) {
    res.errors.push("FATAL line " + e.line + ": " + e.message);
    log("FATAL line " + e.line + ": " + e.message);
}

/* ---------- write result ---------- */

function metaJson(m) {
    if (!m) return "null";
    var fs = [];
    for (var i = 0; i < m.missingFonts.length; i++) fs.push(jstr(m.missingFonts[i]));
    return '{"w":' + m.w + ',"h":' + m.h + ',"panels":' + m.panels +
           ',"missingFonts":[' + fs.join(",") + ']}';
}

var buf = ["{", '"ok":' + res.ok + ',"fail":' + res.fail];
buf.push(',"meta":' + metaJson(res.meta));
buf.push(',"errors":[');
for (var ei = 0; ei < res.errors.length; ei++) buf.push((ei ? "," : "") + jstr(res.errors[ei]));
buf.push('],"jobs":[');
for (var jj = 0; jj < res.jobs.length; jj++) {
    var j = res.jobs[jj];
    var parts = [];
    parts.push('"id":' + jstr(j.id));
    parts.push('"out":' + jstr(j.out));
    parts.push('"written":' + (j.written ? "true" : "false"));
    var ws = [];
    for (var wi = 0; wi < j.warnings.length; wi++) ws.push(jstr(j.warnings[wi]));
    parts.push('"warnings":[' + ws.join(",") + ']');
    var ts = [];
    for (var t2 = 0; t2 < j.texts.length; t2++) {
        var tt = j.texts[t2];
        ts.push('{"layer":' + jstr(tt.layer) + ',"value":' + jstr(tt.value) +
            ',"rounds":' + tt.rounds + ',"w":' + tt.w + ',"h":' + tt.h +
            ',"anchor":' + jstr(tt.anchor) + ',"panel":' + jstr(tt.panel) + '' +
            ',"box":[' + tt.box.join(",") + '],"origBox":[' + tt.origBox.join(",") + ']}');
    }
    parts.push('"texts":[' + ts.join(",") + ']');
    var is = [];
    for (var i2 = 0; i2 < j.images.length; i2++) {
        var mm = j.images[i2];
        is.push('{"layer":' + jstr(mm.layer) + ',"mode":' + jstr(mm.mode) +
            ',"vAlign":' + jstr(mm.vAlign) +
            ',"box":[' + mm.box.join(",") + '],"scale":' + (mm.scale === null ? "null" : mm.scale) + '}');
    }
    parts.push('"images":[' + is.join(",") + ']');
    var vs = [];
    for (var vi2 = 0; vi2 < (j.variants || []).length; vi2++) {
        var vv = j.variants[vi2];
        vs.push('{"out":' + jstr(vv.out) + ',"w":' + vv.w + ',"h":' + vv.h +
            ',"written":' + (vv.written ? "true" : "false") +
            ',"error":' + jstr(vv.error || "") + '}');
    }
    parts.push('"variants":[' + vs.join(",") + ']');
    buf.push((jj ? "," : "") + "{" + parts.join(",") + "}");
}
buf.push("]}");

var out = new File(RES_PATH);
out.encoding = "UTF8";
out.open("w");
out.write(buf.join(""));
out.close();

log("SUMMARY ok=" + res.ok + " fail=" + res.fail);
logFile.close();
try { app.quit(); } catch (e) {}
