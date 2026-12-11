// =====================================================================
// poster-batch-refresh :: Illustrator engine
// ---------------------------------------------------------------------
// PURE ASCII ONLY. ExtendScript reads files with the system code page;
// any non-ASCII byte here makes the whole script fail silently.
// All Chinese text travels through ctx.json / result.json.
//
// Modes (ctx.mode):
//   "probe" : dump artboards, text frames, image items. Read-only.
//   "apply" : replace text by content/layer match + swap images, then
//             export every artboard and save a copy of the source file.
//
// AI API quirks this file encodes (each cost a debug cycle):
//   * TextFrame.visible does NOT exist  -> use .hidden
//   * pageItem.name is usually "" for text created in the UI
//     -> matching by old content is the primary strategy, name is a hint
//   * coordinates are y-up; geometricBounds = [l, t, r, b] with t > b
//   * no native JSON -> eval() to parse, hand-rolled serializer to emit
//   * exportFile() writes one artboard when artBoardClipping is on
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

// ---------------------------------------------------------------------
// serialization
// ---------------------------------------------------------------------
function esc(s) {
    if (s === null || s === undefined) return "";
    s = String(s);
    var o = "";
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i);
        var n = s.charCodeAt(i);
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

function writeResult(obj) {
    try {
        var f = new File(RES_PATH);
        f.encoding = "UTF-8";
        f.open("w");
        f.write(obj);
        f.close();
        return true;
    } catch (e) {
        log("writeResult failed: " + e);
        return false;
    }
}

// ---------------------------------------------------------------------
// geometry helpers
// ---------------------------------------------------------------------
function bbox(it) {
    var b = it.geometricBounds; // [l, t, r, b]
    return { l: b[0], t: b[1], r: b[2], b: b[3], w: b[2] - b[0], h: b[1] - b[3] };
}
function centerOf(b) { return [(b.l + b.r) / 2, (b.t + b.b) / 2]; }

// ---------------------------------------------------------------------
// traversal: text frames, placed, raster, groups (recursive)
// ---------------------------------------------------------------------
var COLLECT = { texts: [], placed: [], raster: [], groups: 0 };

function walk(container, depth, parentName) {
    var items;
    try { items = container.pageItems; } catch (e) { return; }
    for (var i = 0; i < items.length; i++) {
        var it = items[i];
        var tn = "";
        try { tn = it.typename; } catch (e) { continue; }

        if (tn === "TextFrame") {
            var rec = { item: it, depth: depth, parent: parentName };
            try {
                var bb = bbox(it);
                var size = 0, font = "", fontStyle = "";
                try { size = it.textRange.characterAttributes.size; } catch (e) {}
                try { font = it.textRange.characterAttributes.textFont.name; } catch (e) {}
                try { fontStyle = it.textRange.characterAttributes.textFont.style; } catch (e) {}
                rec.name = it.name || "";
                rec.contents = it.contents;
                rec.size = size;
                rec.font = font;
                rec.fontStyle = fontStyle;
                rec.kind = String(it.kind);
                rec.bb = bb;
                rec.hidden = (it.hidden === true);
                rec.locked = (it.locked === true);
                rec.opacity = (typeof it.opacity === "number") ? it.opacity : 100;
                COLLECT.texts.push(rec);
            } catch (e) { log("text read err: " + e); }

        } else if (tn === "GroupItem") {
            COLLECT.groups++;
            var gname = "";
            try { gname = it.name || ""; } catch (e) {}
            walk(it, depth + 1, gname || parentName);

        } else if (tn === "PlacedItem") {
            try {
                var pb = bbox(it);
                var fp = "";
                try { fp = it.file ? it.file.fsName : ""; } catch (e) {}
                COLLECT.placed.push({
                    item: it, name: it.name || "", file: fp, bb: pb,
                    hidden: (it.hidden === true), parent: parentName
                });
            } catch (e) { log("placed read err: " + e); }

        } else if (tn === "RasterItem") {
            try {
                var rb = bbox(it);
                COLLECT.raster.push({
                    item: it, name: it.name || "", bb: rb,
                    hidden: (it.hidden === true), parent: parentName
                });
            } catch (e) { log("raster read err: " + e); }

        } else if (tn === "CompoundPathItem" || tn === "PathItem") {
            // symbols / vector QR codes land here; ignore for now
        }
    }
}

// ---------------------------------------------------------------------
// text replacement with overflow control
// ---------------------------------------------------------------------
function setSize(tf, px) {
    try { tf.textRange.characterAttributes.size = px; } catch (e) { log("size err: " + e); }
}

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

/* Break a too-wide line instead of shrinking it: dropping a subtitle from
   36px to 22px keeps it inside the box and destroys the hierarchy.
   Breaks prefer separators so words are not sliced in half. */
function wrapToWidth(tf, maxW, maxLines) {
    var b = bbox(tf);
    if (b.w <= maxW + 0.5) return 0;
    var txt = String(tf.contents).replace(/\r\n?/g, "\n").replace(/\n/g, "");
    if (txt.length < 2) return 0;
    var tw = textWeight(txt);
    if (tw <= 0) return 0;

    var cap = maxW * tw / b.w;
    if (cap <= 0) return 0;

    var SEPS = "\u00b7\u2022|\/\-\uff0c\u3001 ";
    var lines = [], cur = "", curW = 0;
    for (var i = 0; i < txt.length; i++) {
        var ch = txt.charAt(i);
        var cwv = charWeight(ch);
        if (curW + cwv > cap && cur.length > 0) {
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

    tf.contents = lines.join("\r");
    return lines.length;
}

function applyJustification(tf, just) {
    // every paragraph, not just the first: a wrapped block must centre each line
    try {
        for (var i = 0; i < tf.paragraphs.length; i++) {
            tf.paragraphs[i].paragraphAttributes.horizontalAlignment = just;
        }
    } catch (e) { log("just err: " + e); }
}

function replaceText(rec, newText, opt) {
    var tf = rec.item;
    var before = bbox(tf);
    var oldContents = tf.contents;
    var oldSize = rec.size || 0;
    if (oldSize <= 0) { try { oldSize = tf.textRange.characterAttributes.size; } catch (e) {} }

    try {
        tf.contents = String(newText).replace(/\r\n?/g, "\n").replace(/\n/g, "\r");
    } catch (e) {
        return { ok: false, err: String(e) };
    }

    var info = {
        name: rec.name, old: oldContents, newText: String(newText),
        beforeW: before.w, beforeH: before.h,
        sizeBefore: oldSize, sizeAfter: oldSize,
        wrapped: 0, shrunk: false, shrinkRatio: 1
    };

    // a centred layer's width is the ORIGINAL string's width, not the room
    // available; allow modest growth, then cap against the canvas
    var maxGrow = (opt && opt.maxGrow) ? Number(opt.maxGrow) : 1.15;
    var maxW = (opt && opt.maxWidth) ? Number(opt.maxWidth) : before.w * maxGrow;
    var canvasW = (CTX.canvas && CTX.canvas.w > 0) ? CTX.canvas.w : 0;
    if (canvasW > 0 && maxW > canvasW * 0.92) maxW = canvasW * 0.92;
    var maxH = (opt && opt.maxHeight) ? Number(opt.maxHeight) : before.h * 1.42;

    // 1) wrap first, keep the type size
    if (opt && opt.wrap) {
        try {
            var linesAllowed = (opt.maxLines && Number(opt.maxLines) > 1) ? Number(opt.maxLines) : 2;
            info.wrapped = wrapToWidth(tf, maxW, linesAllowed);
            if (info.wrapped) {
                applyJustification(tf, Justification.CENTER);
                if (!(opt && opt.maxHeight)) maxH = before.h * (info.wrapped * 1.30 + 0.15);
            }
        } catch (e) { log("wrap err: " + e); }
    }

    // 2) shrink only as far as the floor allows
    var floor = (opt && opt.shrinkFloor) ? Number(opt.shrinkFloor) : 0.55;
    var totalScale = 1;
    for (var pass = 0; pass < 10; pass++) {
        var b = bbox(tf);
        if (b.w <= 0 || b.h <= 0) break;
        var k = 1;
        if (maxW > 0 && b.w > maxW + 0.6) k = Math.min(k, maxW / b.w);
        if (maxH > 0 && b.h > maxH + 0.6) k = Math.min(k, maxH / b.h);
        if (k >= 0.995) break;
        var eff = Math.max(k * 0.985, floor);
        if (eff >= 0.995) break;
        var cur = 0;
        try { cur = tf.textRange.characterAttributes.size; } catch (e) { break; }
        if (cur <= 2) break;
        setSize(tf, cur * eff);
        totalScale *= eff;
        info.shrunk = true;
    }

    info.shrinkRatio = Math.round(totalScale * 100) / 100;
    try { info.sizeAfter = Math.round(tf.textRange.characterAttributes.size * 10) / 10; } catch (e) {}
    info.severe = (totalScale < 0.78);

    // 3) re-anchor so a longer string does not drift off centre
    var fin = bbox(tf);
    if (opt && opt.reanchor !== false) {
        var dx = 0, dy = 0;
        var just = "";
        try { just = String(tf.paragraphs[0].paragraphAttributes.horizontalAlignment); } catch (e) {}
        if (just.indexOf("CENTER") >= 0) {
            dx = ((before.l + before.r) / 2) - ((fin.l + fin.r) / 2);
        } else if (just.indexOf("RIGHT") >= 0) {
            dx = before.r - fin.r;
        } else {
            dx = before.l - fin.l;
        }
        // vertical: keep the top edge, which is what the eye reads as alignment
        dy = before.t - fin.t;
        if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
            try { tf.translate(dx, dy); info.recentered = true; } catch (e) {}
        }
    }

    var f2 = bbox(tf);
    info.finalW = f2.w;
    info.finalH = f2.h;
    info.overflow = (f2.w > maxW + 0.6 || f2.h > maxH + 0.6);
    return { ok: true, info: info };
}

// ---------------------------------------------------------------------
// image / QR replacement
// ---------------------------------------------------------------------
function fitInto(item, target, mode) {
    // item is a PlacedItem already positioned; scale to fit target box
    var b = bbox(item);
    if (b.w <= 0 || b.h <= 0) return false;
    var sx, sy;
    if (mode === "cover") {
        var k = Math.max(target.w / b.w, target.h / b.h);
        sx = k; sy = k;
    } else {
        var k2 = Math.min(target.w / b.w, target.h / b.h);
        sx = k2; sy = k2;
    }
    try {
        item.resize(sx * 100, sy * 100);
    } catch (e) { log("resize err: " + e); return false; }
    // recentre on target centre
    var nb = bbox(item);
    var nc = centerOf(nb);
    var tc = centerOf(target);
    try { item.translate(tc[0] - nc[0], tc[1] - nc[1]); } catch (e) { log("translate err: " + e); }
    return true;
}

function placeImage(doc, path, target, mode) {
    var f = new File(path);
    if (!f.exists) return { ok: false, err: "image file not found: " + path };
    var pi = null;
    try {
        pi = doc.placedItems.add();
        pi.file = f;
    } catch (e) {
        return { ok: false, err: "place failed: " + e };
    }
    fitInto(pi, target, mode || "contain");
    return { ok: true, item: pi };
}

// ---------------------------------------------------------------------
// PROBE
// ---------------------------------------------------------------------
function doProbe() {
    var doc = app.activeDocument;
    var out = [];
    out.push('{"ok":true');
    out.push(',"doc":{"name":' + js(doc.name) +
             ',"w":' + jn(doc.width) + ',"h":' + jn(doc.height) +
             ',"cs":' + js(String(doc.documentColorSpace)) +
             ',"path":' + js(doc.fullName ? doc.fullName.fsName : "") + '}');

    // artboards
    out.push(',"artboards":[');
    for (var a = 0; a < doc.artboards.length; a++) {
        var r = doc.artboards[a].artboardRect;
        if (a) out.push(",");
        out.push('{"idx":' + a + ',"name":' + js(doc.artboards[a].name) +
                 ',"rect":[' + jn(r[0]) + ',' + jn(r[1]) + ',' + jn(r[2]) + ',' + jn(r[3]) + ']' +
                 ',"w":' + jn(r[2] - r[0]) + ',"h":' + jn(r[1] - r[3]) + '}');
    }
    out.push(']');

    // texts
    out.push(',"texts":[');
    for (var i = 0; i < COLLECT.texts.length; i++) {
        var t = COLLECT.texts[i];
        if (i) out.push(",");
        out.push('{"idx":' + i +
                 ',"name":' + js(t.name) +
                 ',"contents":' + js(t.contents) +
                 ',"size":' + jn(t.size) +
                 ',"font":' + js(t.font) +
                 ',"fontStyle":' + js(t.fontStyle) +
                 ',"kind":' + js(t.kind.split(".").pop()) +
                 ',"depth":' + t.depth +
                 ',"parent":' + js(t.parent) +
                 ',"hidden":' + jb(t.hidden) +
                 ',"locked":' + jb(t.locked) +
                 ',"bb":[' + jn(t.bb.l) + ',' + jn(t.bb.t) + ',' + jn(t.bb.r) + ',' + jn(t.bb.b) + ']' +
                 ',"w":' + jn(t.bb.w) + ',"h":' + jn(t.bb.h) +
                 ',"cx":' + jn((t.bb.l + t.bb.r) / 2) + ',"cy":' + jn((t.bb.t + t.bb.b) / 2) +
                 '}');
    }
    out.push(']');

    // placed images
    out.push(',"placed":[');
    for (var p = 0; p < COLLECT.placed.length; p++) {
        var pl = COLLECT.placed[p];
        if (p) out.push(",");
        out.push('{"idx":' + p +
                 ',"name":' + js(pl.name) +
                 ',"file":' + js(pl.file) +
                 ',"parent":' + js(pl.parent) +
                 ',"hidden":' + jb(pl.hidden) +
                 ',"bb":[' + jn(pl.bb.l) + ',' + jn(pl.bb.t) + ',' + jn(pl.bb.r) + ',' + jn(pl.bb.b) + ']' +
                 ',"w":' + jn(pl.bb.w) + ',"h":' + jn(pl.bb.h) +
                 ',"cx":' + jn((pl.bb.l + pl.bb.r) / 2) + ',"cy":' + jn((pl.bb.t + pl.bb.b) / 2) +
                 '}');
    }
    out.push(']');

    // raster (embedded bitmaps, e.g. flattened QR)
    out.push(',"raster":[');
    for (var q = 0; q < COLLECT.raster.length; q++) {
        var ra = COLLECT.raster[q];
        if (q) out.push(",");
        out.push('{"idx":' + q +
                 ',"name":' + js(ra.name) +
                 ',"parent":' + js(ra.parent) +
                 ',"hidden":' + jb(ra.hidden) +
                 ',"bb":[' + jn(ra.bb.l) + ',' + jn(ra.bb.t) + ',' + jn(ra.bb.r) + ',' + jn(ra.bb.b) + ']' +
                 ',"w":' + jn(ra.bb.w) + ',"h":' + jn(ra.bb.h) +
                 ',"cx":' + jn((ra.bb.l + ra.bb.r) / 2) + ',"cy":' + jn((ra.bb.t + ra.bb.b) / 2) +
                 '}');
    }
    out.push(']');
    out.push('}');
    return out.join("");
}

// ---------------------------------------------------------------------
// APPLY
// ---------------------------------------------------------------------
function doApply() {
    var doc = app.activeDocument;
    // canvas centre drives re-anchoring: a longer string must not drift
    CTX.canvas = { w: doc.width, h: doc.height, cx: doc.width / 2 };
    var report = { ok: true, file: doc.name, texts: [], images: [], exports: [], errors: [], warnings: [] };
    var jobs = CTX.textJobs || [];
    var imgJobs = CTX.imageJobs || [];

    // ---- text ------------------------------------------------------
    var used = {};
    for (var j = 0; j < jobs.length; j++) {
        var job = jobs[j];
        var hit = -1;

        // pass 1: exact content match (normalised)
        if (job.old) {
            var want = norm(job.old);
            for (var i = 0; i < COLLECT.texts.length; i++) {
                if (used[i]) continue;
                if (norm(COLLECT.texts[i].contents) === want) { hit = i; break; }
            }
            // pass 2: containment
            if (hit < 0) {
                for (var i2 = 0; i2 < COLLECT.texts.length; i2++) {
                    if (used[i2]) continue;
                    if (norm(COLLECT.texts[i2].contents).indexOf(want) >= 0) { hit = i2; break; }
                }
            }
        }
        // pass 3: by layer name
        if (hit < 0 && job.layer) {
            for (var i3 = 0; i3 < COLLECT.texts.length; i3++) {
                if (used[i3]) continue;
                if (COLLECT.texts[i3].name === job.layer) { hit = i3; break; }
            }
        }
        // pass 4: by explicit index (last resort, only if given)
        if (hit < 0 && job.idx !== undefined && job.idx !== null && job.idx >= 0
            && job.idx < COLLECT.texts.length && !used[job.idx]) {
            hit = job.idx;
        }

        if (hit < 0) {
            report.warnings.push("text not found: field=" + job.field + " old=" + job.old);
            continue;
        }
        used[hit] = true;
        var r = replaceText(COLLECT.texts[hit], job["new"], job);
        if (!r.ok) {
            report.errors.push("replace failed (" + job.field + "): " + r.err);
        } else {
            r.info.field = job.field;
            if (r.info.overflow) report.warnings.push("still overflowing after shrink: " + job.field);
            if (r.info.severe) {
                report.warnings.push(
                    "text shrank to " + Math.round(r.info.shrinkRatio * 100) + "% (" + job.field +
                    "): new copy is much longer than the original, consider trimming it or enabling wrap");
            }
            report.texts.push(r.info);
        }
    }

    // ---- images ----------------------------------------------------
    for (var k = 0; k < imgJobs.length; k++) {
        var ij = imgJobs[k];
        // the runner sends the layer name under "layer"; normalise it
        if (!ij.name && ij.layer) ij.name = ij.layer;
        var target = null, hitItem = null, kind = "";

        // try placed items first (relink keeps everything else intact)
        var pi = -1;
        for (var a = 0; a < COLLECT.placed.length; a++) {
            if (ij.oldFile && COLLECT.placed[a].file &&
                COLLECT.placed[a].file.split(/[\\\/]/).pop() === ij.oldFile.split(/[\\\/]/).pop()) {
                pi = a; hitItem = COLLECT.placed[a].item; kind = "placed"; target = COLLECT.placed[a].bb; break;
            }
            if (ij.name && COLLECT.placed[a].name === ij.name) {
                pi = a; hitItem = COLLECT.placed[a].item; kind = "placed"; target = COLLECT.placed[a].bb; break;
            }
        }
        // then raster items (embedded bitmap: hide + place new on top)
        if (!hitItem) {
            for (var b2 = 0; b2 < COLLECT.raster.length; b2++) {
                if (ij.name && COLLECT.raster[b2].name === ij.name) {
                    hitItem = COLLECT.raster[b2].item; kind = "raster"; target = COLLECT.raster[b2].bb; break;
                }
            }
        }
        if (!hitItem && ij.idx !== undefined && ij.idx !== null) {
            // explicit pick from probe output
            if (ij.idxKind === "raster" && COLLECT.raster[ij.idx]) {
                hitItem = COLLECT.raster[ij.idx].item; kind = "raster"; target = COLLECT.raster[ij.idx].bb;
            } else if (COLLECT.placed[ij.idx]) {
                hitItem = COLLECT.placed[ij.idx].item; kind = "placed"; target = COLLECT.placed[ij.idx].bb;
            }
        }
        if (!hitItem || !target) {
            report.warnings.push("image slot not found: " + (ij.name || ij.oldFile || ("idx=" + ij.idx)));
            continue;
        }

        var nb = { l: target.l, t: target.t, r: target.r, b: target.b, w: target.w, h: target.h };
        var rec = { name: ij.name || "", kind: kind, box: [nb.l, nb.t, nb.r, nb.b], newFile: ij.image };

        if (kind === "placed") {
            // relink in place, then refit to the original box
            try {
                var f = new File(ij.image);
                if (!f.exists) throw new Error("image not found: " + ij.image);
                hitItem.file = f;
                fitInto(hitItem, nb, ij.mode || "contain");
                rec.method = "relink";
                report.images.push(rec);
            } catch (e) {
                report.errors.push("relink failed: " + e);
            }
        } else {
            // embedded bitmap: hide it, drop the new one exactly over the box
            try {
                hitItem.hidden = true;
                var pr = placeImage(doc, ij.image, nb, ij.mode || "contain");
                if (pr.ok) {
                    try { pr.item.name = ij.name || ("qr_" + k); } catch (e) {}
                    rec.method = "hide+place";
                    report.images.push(rec);
                } else {
                    report.errors.push(pr.err);
                }
            } catch (e) {
                report.errors.push("replace raster failed: " + e);
            }
        }
    }

    // ---- export ----------------------------------------------------
    var outDir = new Folder(CTX.outDir);
    if (!outDir.exists) outDir.create();
    var fmt = (CTX.format || "png").toLowerCase();
    var base = CTX.baseName || doc.name.replace(/\.[^.]+$/, "");
    var multi = doc.artboards.length > 1;

    for (var ab = 0; ab < doc.artboards.length; ab++) {
        try {
            doc.artboards.setActiveArtboardIndex(ab);
            var abName = doc.artboards[ab].name || ("artboard" + (ab + 1));
            var safe = String(abName).replace(/[\\\/:*?"<>|]/g, "_");
            var ext = (fmt === "jpg" || fmt === "jpeg") ? ".jpg" : ".png";
            var name = multi ? (base + "_" + pad2(ab + 1) + "_" + safe + ext) : (base + ext);
            var target = new File(outDir.fsName + "/" + name);

            if (ext === ".jpg") {
                var jo = new ExportOptionsJPEG();
                jo.artBoardClipping = true;
                jo.antiAliasing = true;
                jo.qualitySetting = CTX.quality || 92;
                jo.horizontalScale = 100;
                jo.verticalScale = 100;
                doc.exportFile(target, ExportType.JPEG, jo);
            } else {
                var po = new ExportOptionsPNG24();
                po.artBoardClipping = true;
                po.antiAliasing = true;
                po.transparency = false;
                po.horizontalScale = 100;
                po.verticalScale = 100;
                doc.exportFile(target, ExportType.PNG24, po);
            }
            report.exports.push({ artboard: ab, name: name, path: target.fsName });
        } catch (e) {
            report.errors.push("export artboard " + ab + " failed: " + e);
        }
    }

    // ---- save a copy of the source -------------------------------
    if (CTX.saveSource) {
        try {
            var sp = new File(CTX.saveSource);
            var spFolder = sp.parent;
            if (spFolder && !spFolder.exists) spFolder.create();
            doc.saveAs(sp);
            report.savedSource = sp.fsName;
        } catch (e) {
            report.errors.push("save source failed: " + e);
        }
    }

    // ---- emit ------------------------------------------------------
    var o = [];
    o.push('{"ok":' + jb(report.errors.length === 0) +
           ',"file":' + js(report.file) +
           ',"savedSource":' + js(report.savedSource || "") +
           ',"texts":[');
    for (var x = 0; x < report.texts.length; x++) {
        var t = report.texts[x];
        if (x) o.push(",");
        o.push('{"field":' + js(t.field) +
               ',"old":' + js(t.old) +
               ',"new":' + js(t.newText) +
               ',"sizeBefore":' + jn(t.sizeBefore) + ',"sizeAfter":' + jn(t.sizeAfter) +
               ',"shrinkRatio":' + jn(t.shrinkRatio) +
               ',"beforeW":' + jn(t.beforeW) + ',"afterW":' + jn(t.finalW || t.afterW) +
               ',"beforeH":' + jn(t.beforeH) + ',"afterH":' + jn(t.finalH || t.afterH) +
               ',"shrunk":' + jb(t.shrunk) + ',"wrapped":' + jn(t.wrapped) +
               ',"severe":' + jb(t.severe || false) +
               ',"overflow":' + jb(t.overflow || false) +
               ',"recentered":' + jb(t.recented || t.recentered || false) + '}');
    }
    o.push('],"images":[');
    for (var y = 0; y < report.images.length; y++) {
        var im = report.images[y];
        if (y) o.push(",");
        o.push('{"name":' + js(im.name) + ',"kind":' + js(im.kind) +
               ',"method":' + js(im.method) + ',"box":[' + im.box.join(",") + ']' +
               ',"newFile":' + js(im.newFile) + '}');
    }
    o.push('],"exports":[');
    for (var z = 0; z < report.exports.length; z++) {
        var ex = report.exports[z];
        if (z) o.push(",");
        o.push('{"artboard":' + ex.artboard + ',"name":' + js(ex.name) + '}');
    }
    o.push('],"warnings":[');
    for (var w = 0; w < report.warnings.length; w++) {
        if (w) o.push(",");
        o.push(js(report.warnings[w]));
    }
    o.push('],"errors":[');
    for (var e2 = 0; e2 < report.errors.length; e2++) {
        if (e2) o.push(",");
        o.push(js(report.errors[e2]));
    }
    o.push(']}');
    return o.join("");
}

function pad2(n) { return (n < 10 ? "0" : "") + n; }

// normalise for matching: strip spaces, unify full-width chars, drop line breaks
function norm(s) {
    if (s === null || s === undefined) return "";
    s = String(s);
    var out = "";
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i);
        var n = s.charCodeAt(i);
        if (c === "\r" || c === "\n" || c === " " || c === "\u3000" || c === "\t") continue;
        if (n >= 0xff01 && n <= 0xff5e) c = String.fromCharCode(n - 0xfee0);
        else if (c === "\uff0d") c = "-";
        else if (c === "\u2014" || c === "\u2013" || c === "~" || c === "\uff5e") c = "-";
        out += c;
    }
    return out;
}

// ---------------------------------------------------------------------
// main
// ---------------------------------------------------------------------
try {
    log("=== start mode=" + CTX.mode + " doc=" + app.documents.length);
    if (app.documents.length === 0) {
        throw new Error("no document open in Illustrator");
    }
    var alreadyOpen = false;
    var openedByUs = false;
    if (CTX.openPath) {
        var f = new File(CTX.openPath);
        if (!f.exists) throw new Error("file not found: " + CTX.openPath);
        var tp = f.fsName.toLowerCase();
        for (var di = 0; di < app.documents.length; di++) {
            try {
                if (app.documents[di].fullName && app.documents[di].fullName.fsName.toLowerCase() === tp) {
                    alreadyOpen = true;
                    app.activeDocument = app.documents[di];
                    break;
                }
            } catch (e) {}
        }
        if (!alreadyOpen) { app.open(f); openedByUs = true; log("opened " + CTX.openPath); }
    }
    var doc = app.activeDocument;
    walk(doc, 0, "");

    var payload;
    if (CTX.mode === "probe") {
        payload = doProbe();
    } else {
        payload = doApply();
    }
    writeResult(payload);
    log("=== done");

    // close only what we opened, never the user's documents
    if (CTX.closeAfter && CTX.openPath && !alreadyOpen) {
        try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e) { log("close err: " + e); }
    } else if (alreadyOpen) {
        log("document was already open before this run -- left untouched on close");
    }
} catch (e) {
    var where2 = "";
    try { where2 = " @line " + e.line; } catch (e2) {}
    log("FATAL: " + e + where2);
    if (CTX.closeAfter && openedByUs) {
        try { app.activeDocument.close(SaveOptions.DONOTSAVECHANGES); log("closed dirty doc after fatal"); } catch (e3) {}
    }
    writeResult('{"ok":false,"fatal":' + js(String(e) + where2) + '}');
}
