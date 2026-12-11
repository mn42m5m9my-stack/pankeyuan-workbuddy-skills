#target illustrator
/* ===========================================================================
   PSD-batch-fill Pro - Illustrator engine (v1.5.0)

   Reads a UTF-8 JSON job, unlocks every locked layer / item, clones every
   top-level object that belongs to artboard 0 once per data row, fills any
   number of text frames from the sheet, and saves one .ai with N artboards.

   This file must stay PURE ASCII: ExtendScript reads it with the system code
   page, and a single CJK character in a comment silently kills the whole run.
   All CJK (paths, names, template copy) travels inside the JSON config.
   =========================================================================== */

app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;

var CFG_PATH = "__CFG__";
var RES_PATH = "__RES__";

var LOG = [];
var res = { ok: false, artboards: 0, names: [], warnings: [], error: "",
            unlocked: 0, collected: 0, log: [] };

function logLine(s) { LOG.push(q(String(s))); }

function readJson(p) {
    var f = new File(p);
    if (!f.exists) throw new Error("config not found: " + p);
    f.encoding = "UTF-8";
    f.open("r");
    var s = f.read();
    f.close();
    return eval("(" + s + ")");
}

function writeRes() {
    var out = [];
    out.push("{");
    out.push('"ok":' + (res.ok ? "true" : "false"));
    out.push(',"artboards":' + res.artboards);
    out.push(',"unlocked":' + res.unlocked);
    out.push(',"collected":' + res.collected);
    out.push(',"error":' + q(res.error));
    out.push(',"warnings":[' + res.warnings.join(",") + ']');
    out.push(',"names":[' + res.names.join(",") + ']');
    out.push(',"log":[' + LOG.join(",") + ']');
    out.push("}");
    var f = new File(RES_PATH);
    f.encoding = "UTF-8";
    f.open("w");
    f.write(out.join(""));
    f.close();
}

function q(s) {
    s = String(s === null || s === undefined ? "" : s);
    s = s.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
    s = s.replace(/\r/g, "\\r").replace(/\n/g, "\\n").replace(/\t/g, "\\t");
    return '"' + s + '"';
}

function r2(v) { return Math.round(v * 100) / 100; }

function bstr(it) {
    try {
        var b = it.geometricBounds;
        return r2(b[0]) + "," + r2(b[1]) + "," + r2(b[2]) + "," + r2(b[3]);
    } catch (e) { return "?"; }
}

/* ---------------------------------------------------------------------------
   A locked layer or item silently refuses duplicate()/move(). Unlock the whole
   document (layers first, then every nested page item) before cloning.
   --------------------------------------------------------------------------- */
function unlockItems(c, depth) {
    var n = 0, i;
    try {
        for (i = 0; i < c.pageItems.length; i++) {
            var it = c.pageItems[i];
            try { if (it.locked) { it.locked = false; n++; } } catch (e0) {}
            if (it.typename === "GroupItem" && depth < 8) n += unlockItems(it, depth + 1);
        }
    } catch (e1) {}
    return n;
}

function unlockAll(doc) {
    var n = 0, i;
    for (i = 0; i < doc.layers.length; i++) {
        try {
            if (doc.layers[i].locked) { doc.layers[i].locked = false; n++; }
        } catch (e) {}
    }
    return n + unlockItems(doc, 0);
}

/* Only top-level items are cloned: a group is cloned as one unit, nested items
   must not be cloned twice. Bounds filtering used to drop oversized artwork
   (bleed backgrounds, clipping groups), so we now take everything that merely
   TOUCHES artboard 0, and everything when the template has only one artboard. */
function collectBase(doc, ab0) {
    var all = [], i, it;
    for (i = 0; i < doc.pageItems.length; i++) {
        try {
            it = doc.pageItems[i];
            if (it && it.parent && it.parent.typename !== "Layer") continue;
            all.push(it);
        } catch (e0) {}
    }
    if (doc.artboards.length <= 1) return all;
    var picks = [];
    for (i = 0; i < all.length; i++) {
        try {
            var b = all[i].geometricBounds;
            if (b[2] >= ab0[0] - 1 && b[0] <= ab0[2] + 1 &&
                b[1] >= ab0[3] - 1 && b[3] <= ab0[1] + 1) picks.push(all[i]);
        } catch (e1) { picks.push(all[i]); }
    }
    return picks;
}

/* find a text frame by its ORIGINAL contents (AI text frames have no stable id) */
function findText(container, needle, depth) {
    depth = depth || 0;
    var i, n = 0, g = 0;
    try { n = container.textFrames.length; } catch (e0) {}
    try {
        for (i = 0; i < n; i++) {
            if (String(container.textFrames[i].contents) === needle) return container.textFrames[i];
        }
    } catch (e1) {}
    try { g = container.groupItems.length; } catch (e2) {}
    if (depth < 8) {
        try {
            for (i = 0; i < g; i++) {
                var r = findText(container.groupItems[i], needle, depth + 1);
                if (r) return r;
            }
        } catch (e3) {}
    }
    return null;
}

function findTextIn(items, needle) {
    var i;
    for (i = 0; i < items.length; i++) {
        var it = items[i];
        try {
            if (it.typename === "TextFrame" && String(it.contents) === needle) return it;
        } catch (e0) {}
        try {
            if (it.typename === "GroupItem") {
                var r = findText(it, needle, 0);
                if (r) return r;
            }
        } catch (e1) {}
    }
    return null;
}

function readColor(tf) {
    try {
        var c = tf.textRange.characterAttributes.fillColor;
        if (c.typename === "CMYKColor")
            return { t: "CMYKColor", v: [c.cyan, c.magenta, c.yellow, c.black] };
        if (c.typename === "RGBColor")
            return { t: "RGBColor", v: [c.red, c.green, c.blue] };
        if (c.typename === "GrayColor")
            return { t: "GrayColor", v: [c.gray] };
        return { t: c.typename, v: [] };
    } catch (e) { return { t: "", v: [] }; }
}

function isWhite(c) {
    if (!c) return false;
    if (c.t === "CMYKColor" && c.v.length === 4)
        return c.v[0] === 0 && c.v[1] === 0 && c.v[2] === 0 && c.v[3] === 0;
    if (c.t === "RGBColor" && c.v.length === 3)
        return c.v[0] >= 250 && c.v[1] >= 250 && c.v[2] >= 250;
    if (c.t === "GrayColor" && c.v.length === 1) return c.v[0] >= 95;
    return false;
}

function colorFromCfg(a) {
    if (!a || !a.length) return null;
    if (a.length >= 4) return { t: "CMYKColor", v: [a[0], a[1], a[2], a[3]] };
    if (a.length === 3) return { t: "RGBColor", v: [a[0], a[1], a[2]] };
    if (a.length === 1) return { t: "GrayColor", v: [a[0]] };
    return null;
}

function setColor(tf, c) {
    try {
        var nc;
        if (c.t === "CMYKColor") {
            nc = new CMYKColor();
            nc.cyan = c.v[0]; nc.magenta = c.v[1]; nc.yellow = c.v[2]; nc.black = c.v[3];
        } else if (c.t === "RGBColor") {
            nc = new RGBColor();
            nc.red = c.v[0]; nc.green = c.v[1]; nc.blue = c.v[2];
        } else if (c.t === "GrayColor") {
            nc = new GrayColor(); nc.gray = c.v[0];
        } else return;
        tf.textRange.characterAttributes.fillColor = nc;
    } catch (e) {}
}

function fieldValue(row, spec, idx) {
    var v = "";
    if (row.values && spec.from) {
        try { v = row.values[spec.from]; } catch (e0) {}
    } else if (idx === 0) {
        v = row.value;
    }
    v = String(v === null || v === undefined ? "" : v);
    var blanks = spec.blankAs || [];
    var i;
    for (i = 0; i < blanks.length; i++) if (v === String(blanks[i])) v = "";
    if (v === "/" || v === "-") v = "";
    return v;
}

/* set copy, keep the base point size when it fits, shrink when it does not,
   re-centre on the template optical centre, then make sure the text sits above
   any background plate that was cloned in the same group */
function fillOne(tf, value, baseSize, maxW, centerX, col) {
    /* A blank cell means "leave this frame empty". Asking Illustrator for the
       geometry / character attributes of an EMPTY text frame can raise
       "Illegal Argument", so bail out before touching any of that. */
    if (!value) {
        try { tf.contents = ""; } catch (eBlank) {}
        return { size: baseSize, w: 0 };
    }
    tf.contents = String(value);
    if (col) setColor(tf, col);
    try { tf.textRange.characterAttributes.size = baseSize; } catch (e0) {}
    var b = tf.geometricBounds;
    var w = b[2] - b[0];
    if (maxW > 0 && w > maxW + 0.5) {
        var ratio = maxW / w;
        if (ratio < 0.2) ratio = 0.2;
        try { tf.textRange.characterAttributes.size = baseSize * ratio; } catch (e1) {}
        b = tf.geometricBounds;
    }
    var cx = (b[0] + b[2]) / 2;
    var dx = centerX - cx;
    if (Math.abs(dx) > 0.1) {
        try { tf.translate(dx, 0); } catch (e2) {}
    }
    try { tf.zOrder(ZOrderMethod.BRINGTOFRONT); } catch (e3) {}
    var sz = baseSize, w2 = w;
    try { sz = tf.textRange.characterAttributes.size; } catch (e4) {}
    try { var nb = tf.geometricBounds; w2 = nb[2] - nb[0]; } catch (e5) {}
    return { size: sz, w: w2 };
}

try {
    var cfg = readJson(CFG_PATH);
    var rows = cfg.rows || [];
    if (!rows.length) throw new Error("no rows in config");

    var specs = cfg.fields || [];
    if (!specs.length && cfg.text) specs = [cfg.text];
    if (!specs.length) throw new Error("no text/fields mapping in config");

    var tpl = new File(cfg.template);
    if (!tpl.exists) throw new Error("template not found");
    var doc = app.open(tpl);
    logLine("opened " + doc.name + " artboards=" + doc.artboards.length);

    var ab0 = doc.artboards[0].artboardRect;
    var AW = ab0[2] - ab0[0];
    var AH = ab0[1] - ab0[3];
    logLine("artboard " + r2(AW) + "x" + r2(AH));

    res.unlocked = unlockAll(doc);
    logLine("unlocked " + res.unlocked + " locked layers/items before cloning");

    var li;
    for (li = 0; li < doc.layers.length; li++) {
        try {
            logLine("layer[" + li + "]=" + doc.layers[li].name +
                    " locked=" + doc.layers[li].locked +
                    " visible=" + doc.layers[li].visible +
                    " items=" + doc.layers[li].pageItems.length);
        } catch (eL) {}
    }

    var base = collectBase(doc, ab0);
    res.collected = base.length;
    logLine("collected " + base.length + " top-level items on artboard 0");
    var bi;
    for (bi = 0; bi < base.length; bi++) {
        var it0 = base[bi];
        var s = "  item[" + bi + "] " + it0.typename +
                " locked=" + it0.locked + " hidden=" + it0.hidden + " b=" + bstr(it0);
        try { s += " z=" + it0.zOrderPosition; } catch (eZ) {}
        if (it0.typename === "TextFrame") {
            try { s += " text=" + it0.contents; } catch (eT) {}
            try { s += " size=" + r2(it0.textRange.characterAttributes.size); } catch (eS) {}
            try {
                var cc = it0.textRange.characterAttributes.fillColor;
                s += " color=" + cc.typename;
                if (cc.typename === "RGBColor")
                    s += "(" + r2(cc.red) + "," + r2(cc.green) + "," + r2(cc.blue) + ")";
                if (cc.typename === "CMYKColor")
                    s += "(" + r2(cc.cyan) + "," + r2(cc.magenta) + "," + r2(cc.yellow) + "," + r2(cc.black) + ")";
            } catch (eC) {}
        }
        logLine(s);
    }
    if (!base.length) throw new Error("nothing on artboard 0");

    /* cache each field's template geometry BEFORE any clone is renamed */
    var si;
    for (si = 0; si < specs.length; si++) {
        var sp = specs[si];
        var tf0 = findText(doc, sp.matchContent || "", 0);
        if (!tf0) {
            sp.missing = true;
            res.warnings.push(q("field " + (si + 1) + ": template text '" +
                                String(sp.matchContent || "") + "' not found"));
            logLine("field[" + si + "] from=" + sp.from + " MISSING template frame");
            continue;
        }
        var tb = tf0.geometricBounds;
        sp.baseSize = tf0.textRange.characterAttributes.size;
        sp.baseCX = (tb[0] + tb[2]) / 2;
        sp.maxW = sp.maxWidth ? sp.maxWidth : (tb[2] - tb[0]);
        sp.tplColor = readColor(tf0);
        logLine("field[" + si + "] from=" + sp.from + " match=" + sp.matchContent +
                " size=" + r2(sp.baseSize) + " w=" + r2(tb[2] - tb[0]) +
                " maxW=" + r2(sp.maxW) + " color=" + sp.tplColor.t +
                "(" + sp.tplColor.v.join(",") + ")");
    }

    /* Template colours are kept by default: a white caption usually sits on a
       dark badge on purpose. Only recolor when the caller asks for it, either
       per field with "color": [c,m,y,k] / [r,g,b], or globally with
       cfg.recolorWhite (white text on a light plate). */
    var recolor = cfg.recolorWhite === true;
    var autoColor = { t: "CMYKColor", v: [0, 0, 0, 100] };
    for (si = 0; si < specs.length; si++) {
        if (!specs[si].missing && specs[si].tplColor && !isWhite(specs[si].tplColor)) {
            autoColor = specs[si].tplColor;
            break;
        }
    }
    for (si = 0; si < specs.length; si++) {
        if (specs[si].missing) continue;
        specs[si].useColor = colorFromCfg(specs[si].color) ||
                             (recolor && isWhite(specs[si].tplColor) ? autoColor : null);
        if (specs[si].useColor)
            logLine("field[" + si + "] ink -> " + specs[si].useColor.t +
                    "(" + specs[si].useColor.v.join(",") + ")");
    }

    var cols = cfg.cols || 6;
    var gap = cfg.gap === undefined ? 30 : cfg.gap;

    /* Clone item by item instead of rebuilding into one group: grouping reverses
       the stacking order and drops locked artwork. Originals stay untouched on
       artboard 0, so row 0 is a pixel-perfect copy of the template. */
    var clones = [base];
    var k, j;
    for (k = 1; k < rows.length; k++) {
        var cx = (k % cols) * (AW + gap);
        var cy = -Math.floor(k / cols) * (AH + gap);
        var arr = [];
        for (j = 0; j < base.length; j++) {
            var c = null;
            try {
                c = base[j].duplicate(base[j].parent, ElementPlacement.PLACEATEND);
            } catch (eD0) {
                try { c = base[j].duplicate(); } catch (eD1) {}
            }
            if (c) {
                try { c.translate(cx, cy); } catch (eD2) {}
                arr.push(c);
            }
        }
        /* normalise stacking: SENDTOBACK in base order keeps base[0] on top
           without letting a background plate cover the text frames */
        for (j = 0; j < arr.length; j++) {
            try { arr[j].zOrder(ZOrderMethod.SENDTOBACK); } catch (eD3) {}
        }
        if (arr.length !== base.length)
            res.warnings.push(q("row " + (k + 1) + ": cloned " + arr.length +
                                "/" + base.length + " items"));
        clones.push(arr);
    }
    logLine("cloned to " + clones.length + " cards");

    for (var k2 = 0; k2 < rows.length; k2++) {
        var cx2 = (k2 % cols) * (AW + gap);
        var cy2 = -Math.floor(k2 / cols) * (AH + gap);
        /* row 0 reuses the template's own artboard */
        var ab = (k2 === 0) ? doc.artboards[0]
                            : doc.artboards.add([cx2, cy2, cx2 + AW, cy2 - AH]);
        var label = String(rows[k2].label || ("item" + (k2 + 1)));
        try { ab.name = label; } catch (eA) {}
        res.names.push(q(label));

        for (si = 0; si < specs.length; si++) {
            var sp2 = specs[si];
            if (sp2.missing) continue;
            var tf = findTextIn(clones[k2], sp2.matchContent || "");
            if (!tf) {
                res.warnings.push(q("row " + (k2 + 1) + " field " + (si + 1) +
                                    ": text frame missing in clone"));
                continue;
            }
            try {
                var val = fieldValue(rows[k2], sp2, si);
                var out = fillOne(tf, val, sp2.baseSize, sp2.maxW,
                                  sp2.baseCX + cx2, sp2.useColor);
                if (out.size < sp2.baseSize - 0.5 && val)
                    res.warnings.push(q("row " + (k2 + 1) + " field " + (si + 1) +
                                        ": shrunk to " + r2(out.size) + "pt"));
            } catch (eF) {
                res.warnings.push(q("row " + (k2 + 1) + " field " + (si + 1) +
                                    ": " + String(eF.message)));
            }
        }
    }
    logLine("artboards now " + doc.artboards.length);

    var saveOpts = new IllustratorSaveOptions();
    try { saveOpts.pdfCompatible = true; } catch (eS2) {}
    doc.saveAs(new File(cfg.out), saveOpts);
    logLine("saved " + cfg.out);
    res.artboards = doc.artboards.length;
    res.ok = true;
    try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (eS3) {}
} catch (err) {
    res.error = String(err.message) + " @line " + err.line;
    logLine("FATAL " + res.error);
    try {
        if (typeof doc !== "undefined" && doc) doc.close(SaveOptions.DONOTSAVECHANGES);
    } catch (eS4) {}
}

writeRes();
try { app.quit(); } catch (eS5) {}
