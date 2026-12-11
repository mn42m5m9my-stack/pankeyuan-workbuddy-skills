#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cdp_driver.py —— 复用 browser-automation-cdp 的零依赖 CDP 客户端，封装后台表单操作。

不安装任何新依赖；不修改被复用技能的任何文件。
新增能力：DOM.setFileInputFiles 直接注入本地图片（绕过 Windows 文件对话框）。
定位策略：优先 config/selectors.json 里校准过的选择器；未校准时按【可见文本/标签】匹配；
          失败一律抛错并 dump DOM，绝不硬编码 class 名。
"""
import importlib.util
import json
import os
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent


class DriverError(Exception):
    pass


def load_cdp_module(cdp_skill_dir):
    p = os.path.join(cdp_skill_dir, "scripts", "cdp.py")
    if not os.path.isfile(p):
        raise DriverError("找不到 browser-automation-cdp 的 cdp.py：%s" % p)
    spec = importlib.util.spec_from_file_location("_wb_cdp", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_settings():
    with open(SKILL_DIR / "config" / "settings.json", encoding="utf-8") as f:
        return json.load(f)


# ---------- 页面内通用 JS（全部按文本/语义定位） ----------
JS_FIELDS = r"""
(function(){
  function lab(el){
    var t='';
    if(el.id){ var l=document.querySelector('label[for="'+CSS.escape(el.id)+'"]'); if(l) t=l.innerText.trim(); }
    if(!t){ var p=el.closest('.el-form-item, .ant-form-item, .form-item, .layui-form-item, tr, div');
            if(p){ var l2=p.querySelector('label, .el-form-item__label, .ant-form-item-label');
                   if(l2) t=l2.innerText.trim(); } }
    if(!t && el.parentElement){ t=(el.parentElement.previousElementSibling||{}).innerText||''; t=t.trim(); }
    return t.replace(/^[*＊]\s*/,'');
  }
  var out=[];
  document.querySelectorAll('input,textarea,select').forEach(function(el,i){
    var r=el.getBoundingClientRect();
    out.push({i:i, tag:el.tagName, type:el.type||'', id:el.id||'', name:el.name||'',
              placeholder:el.placeholder||'', label:lab(el), value:(el.value||'').slice(0,80),
              visible:(r.width>0&&r.height>0), disabled:!!el.disabled,
              rect:[Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]});
  });
  return JSON.stringify(out);
})()
"""

JS_CLICK_TEXT = r"""
(function(txt, tags){
  var norm=function(s){return (s||'').replace(/\s/g,'');};
  var els=Array.from(document.querySelectorAll(tags||'button,a,span,div,li'));
  var hit=els.filter(function(e){return norm(e.innerText)===norm(txt) && e.getBoundingClientRect().width>0;});
  if(!hit.length) hit=els.filter(function(e){return norm(e.innerText).indexOf(norm(txt))>=0 && e.getBoundingClientRect().width>0 && norm(e.innerText).length<20;});
  if(!hit.length) return 'NOT_FOUND:'+txt;
  var e=hit[hit.length-1]; e.scrollIntoView({block:'center'}); e.click(); return 'OK';
})(%s, %s)
"""

JS_FILL_BY_LABEL = r"""
(function(label, val){
  var els=Array.from(document.querySelectorAll('input,textarea'));
  function norm(s){return (s||'').replace(/^[*＊]\s*/,'').replace(/[:：\s]/g,'');}
  var target=norm(label);
  var best=null, bestScore=-1;
  els.forEach(function(el){
    if(el.type==='file'||el.disabled) return;
    var cand=[el.placeholder||'', el.name||'', el.id||'', ''];
    if(el.id){var l=document.querySelector('label[for="'+CSS.escape(el.id)+'"]'); if(l)cand.push(l.innerText);}
    var p=el.closest('.el-form-item, .ant-form-item, .form-item, tr, div');
    if(p){var l2=p.querySelector('label, .el-form-item__label, .ant-form-item-label'); if(l2)cand.push(l2.innerText);
          if(p.previousElementSibling)cand.push(p.previousElementSibling.innerText);}
    cand.forEach(function(c){
      var n=norm(c); if(!n) return;
      var s=(n===target)?100:((n.indexOf(target)>=0||target.indexOf(n)>=0)?60:0);
      if(s>bestScore){bestScore=s;best=el;}
    });
  });
  if(!best||bestScore<60) return 'NOT_FOUND:'+label;
  best.scrollIntoView({block:'center'}); best.focus();
  var proto=best.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;
  var d=Object.getOwnPropertyDescriptor(proto,'value');
  if(d&&d.set)d.set.call(best,val); else best.value=val;
  best.dispatchEvent(new Event('input',{bubbles:true}));
  best.dispatchEvent(new Event('change',{bubbles:true}));
  best.dispatchEvent(new Event('blur',{bubbles:true}));
  return 'OK';
})(%s, %s)
"""

JS_APPEND_BY_LABEL = r"""
(function(label, text, sep){
  var els=Array.from(document.querySelectorAll('input,textarea'));
  function norm(s){return (s||'').replace(/^[*＊]\s*/,'').replace(/[:：\s]/g,'');}
  var target=norm(label), best=null, bestScore=-1;
  els.forEach(function(el){
    if(el.type==='file'||el.disabled) return;
    var cand=[el.placeholder||'', el.name||'', el.id||'', ''];
    if(el.id){var l=document.querySelector('label[for="'+CSS.escape(el.id)+'"]'); if(l)cand.push(l.innerText);}
    var p=el.closest('.el-form-item, .ant-form-item, .form-item, tr, div');
    if(p){var l2=p.querySelector('label, .el-form-item__label, .ant-form-item-label'); if(l2)cand.push(l2.innerText);
          if(p.previousElementSibling)cand.push(p.previousElementSibling.innerText);}
    cand.forEach(function(c){
      var n=norm(c); if(!n) return;
      var s=(n===target)?100:((n.indexOf(target)>=0||target.indexOf(n)>=0)?60:0);
      if(s>bestScore){bestScore=s;best=el;}
    });
  });
  if(!best||bestScore<60) return 'NOT_FOUND:'+label;
  var cur=(best.value||'').trim();
  var val=cur ? (cur+sep+text) : text;
  best.scrollIntoView({block:'center'}); best.focus();
  var proto=best.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;
  var d=Object.getOwnPropertyDescriptor(proto,'value');
  if(d&&d.set)d.set.call(best,val); else best.value=val;
  best.dispatchEvent(new Event('input',{bubbles:true}));
  best.dispatchEvent(new Event('change',{bubbles:true}));
  best.dispatchEvent(new Event('blur',{bubbles:true}));
  return 'OK';
})(%s, %s, %s)
"""

JS_SELECT_OPEN = r"""
(function(label){
  var els=Array.from(document.querySelectorAll('input,div,span'));
  function norm(s){return (s||'').replace(/^[*＊]\s*/,'').replace(/[:：\s]/g,'');}
  var t=norm(label);
  var hit=els.filter(function(e){
    var r=e.getBoundingClientRect(); if(r.width<=0)return false;
    if(e.tagName==='INPUT'&&(e.readOnly||e.type==='text')){
      var p=e.closest('.el-form-item, .ant-form-item, .form-item, div');
      var txt=p?(p.innerText||''):'';
      return norm(txt).indexOf(t)>=0 || norm(e.placeholder).indexOf(t)>=0;
    }
    return false;
  });
  if(!hit.length) return 'NOT_FOUND:'+label;
  var e=hit[0]; e.scrollIntoView({block:'center'}); e.click();
  return 'OK';
})(%s)
"""

JS_PICK_OPTION = r"""
(function(txt){
  var norm=function(s){return (s||'').replace(/\s/g,'');};
  var els=Array.from(document.querySelectorAll('.ant-select-item-option,[role=option],li,dd,option,div,span'));
  var vis=els.filter(function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0;});
  var hit=vis.filter(function(e){return norm(e.innerText||e.textContent)===norm(txt);});
  if(!hit.length) hit=vis.filter(function(e){var s=norm(e.innerText||e.textContent); return s.indexOf(norm(txt))>=0 && s.length<60;});
  if(!hit.length) return 'NOT_FOUND:'+txt;
  var e=hit[hit.length-1]; e.scrollIntoView({block:'center'}); e.click(); return 'OK';
})(%s)
"""

JS_APPEND_BY_SELECTOR = r"""
(function(sel, text, sep){
  var el=document.querySelector(sel);
  if(!el) return 'NOT_FOUND:'+sel;
  var cur=(el.value||'').trim();
  var val=cur ? (cur+sep+text) : text;
  el.scrollIntoView({block:'center'}); el.focus();
  var proto=el.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;
  var d=Object.getOwnPropertyDescriptor(proto,'value');
  if(d&&d.set)d.set.call(el,val); else el.value=val;
  el.dispatchEvent(new Event('input',{bubbles:true}));
  el.dispatchEvent(new Event('change',{bubbles:true}));
  el.dispatchEvent(new Event('blur',{bubbles:true}));
  return 'OK';
})(%s, %s, %s)
"""

JS_TYPE_FOCUSED = r"""
(function(t){
  var e=document.activeElement; if(!e) return 'NO_FOCUS';
  var d=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value');
  if(d&&d.set)d.set.call(e,t); else e.value=t;
  e.dispatchEvent(new Event('input',{bubbles:true}));
  e.dispatchEvent(new Event('change',{bubbles:true}));
  return 'OK';
})(%s)
"""

JS_SYNTHETIC_OPEN = r"""
(function(s){
  var e=document.querySelector(s); if(!e) return 'NO_EL';
  var t=e.closest('.ant-select-selector')||e.parentElement;
  t.dispatchEvent(new MouseEvent('mousedown',{bubbles:true,view:window}));
  t.dispatchEvent(new MouseEvent('mouseup',{bubbles:true,view:window}));
  t.dispatchEvent(new MouseEvent('click',{bubbles:true,view:window}));
  return 'OK';
})(%s)
"""

JS_FIND_VISIBLE_OPTION = r"""
(function(txt){
  var norm=function(s){return (s||'').replace(/\s/g,'');};
  var dds=Array.from(document.querySelectorAll('[class*="select-dropdown"]')).filter(function(dd){
    var r=dd.getBoundingClientRect();
    return r.width>0 && r.height>0 && (''+dd.className).indexOf('hidden')<0;
  });
  if(!dds.length) return 'NO_DROPDOWN';
  var dd=dds[dds.length-1];
  var els=Array.from(dd.querySelectorAll('.ant-select-item-option,[role=option]'));
  if(!els.length) return 'NO_DROPDOWN';
  var vis=els.filter(function(e){var r=e.getBoundingClientRect();return r.width>0&&r.height>0;});
  var hit=vis.filter(function(e){return norm(e.innerText||e.textContent)===norm(txt);});
  if(!hit.length) hit=vis.filter(function(e){
    var s=norm(e.innerText||e.textContent); return s.indexOf(norm(txt))>=0 && s.length<60;
  });
  if(!hit.length) return 'NOT_FOUND_IN:'+JSON.stringify(vis.map(function(e){return (e.innerText||'').trim();}).slice(0,20));
  var e=hit[0], r=e.getBoundingClientRect();
  return JSON.stringify({x:r.x+r.width/2, y:r.y+r.height/2, text:(e.innerText||'').trim()});
})(%s)
"""

JS_READ_SELECT_TEXT = r"""
(function(sel){
  var e=document.querySelector(sel); if(!e) return '';
  var p=e.closest('.ant-select'); if(!p) return '';
  var it=p.querySelector('.ant-select-selection-item');
  return it?(it.innerText||'').trim():'';
})(%s)
"""

JS_CLICK_SELECTOR = r"""
(function(sel){
  var el=document.querySelector(sel);
  if(!el) return 'NOT_FOUND:'+sel;
  el.scrollIntoView({block:'center'}); el.click(); el.focus(); return 'OK';
})(%s)
"""

JS_GREEN_CHECKS = r"""
(function(){
  var n=0;
  document.querySelectorAll('i,svg,span,div').forEach(function(e){
    var c=(e.className&&e.className.baseVal!==undefined)?e.className.baseVal:(''+e.className);
    var s=(getComputedStyle(e).color||'')+' '+(getComputedStyle(e).backgroundColor||'');
    if(/success|check|circle-check|el-icon-success/i.test(c)) n++;
  });
  return n;
})()
"""


class Driver:
    def __init__(self, url_contains=None, port=None, target=None):
        self.cfg = load_settings()
        self.cdp = load_cdp_module(self.cfg["cdp_skill_dir"])
        self.port = port or self.cfg.get("cdp_port", 9222)
        self.c = self.cdp.CDPClient(port=self.port)
        marker = url_contains or self.cfg.get("backend", {}).get("url_marker") or "ihuamo.cn"
        self.c.ensure_page(target=target, url_contains=marker)
        self.selectors = {}
        p = SKILL_DIR / self.cfg["paths"]["selectors"]
        if p.is_file():
            with open(p, encoding="utf-8") as f:
                self.selectors = json.load(f)

    # ---- 基础 ----
    def js(self, expr, timeout=None):
        return self.c.evaluate(expr, timeout=timeout).get("value")

    def url(self):
        return self.c.page_url()

    def title(self):
        return self.c.page_title()

    def text(self, max_chars=4000):
        return self.c.page_text(max_chars)

    def wait(self, expr, timeout=15):
        return self.c.wait_for(expr, timeout=timeout)

    def shot(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return self.c.screenshot(str(path))

    # ---- 探测 ----
    def fields(self):
        raw = self.js(JS_FIELDS)
        return json.loads(raw) if raw else []

    def dump(self, out_path):
        data = {"url": self.url(), "title": self.title(),
                "text": self.text(), "fields": self.fields()}
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data

    # ---- 动作 ----
    def click_text(self, text, tags="button,a,span,div,li"):
        expr = JS_CLICK_TEXT % (json.dumps(text, ensure_ascii=False), json.dumps(tags))
        r = self.js(expr)
        if r != "OK":
            raise DriverError("点击失败 %r -> %s（页面结构可能变了，请重跑 calibrate.py）" % (text, r))
        return r

    def fill(self, label, value):
        sel = (self.selectors.get("fields") or {}).get(label)
        if sel:
            return self.fill_selector(sel, value)
        expr = JS_FILL_BY_LABEL % (json.dumps(label, ensure_ascii=False),
                                   json.dumps(str(value), ensure_ascii=False))
        r = self.js(expr)
        if r != "OK":
            raise DriverError("填值失败 字段=%r -> %s（请 dump 页面核对标签文字）" % (label, r))
        return r

    def field_value(self, label):
        sel = (self.selectors.get("fields") or {}).get(label)
        if not sel:
            return None
        return self.js("(function(s){var e=document.querySelector(s);return e?e.value:null;})(%s)"
                       % json.dumps(sel))

    def fill_selector(self, selector, value):
        r = self.c.type_text(selector, str(value))
        if r != "OK":
            raise DriverError("填值失败 选择器=%r -> %s" % (selector, r))
        return r

    def append_by_label(self, label, text, sep="； "):
        """保留系统默认文案，把表格里的发货/安装说明追加在后面。"""
        sel = (self.selectors.get("fields") or {}).get(label)
        if sel:
            r = self.js(JS_APPEND_BY_SELECTOR % (
                json.dumps(sel), json.dumps(str(text), ensure_ascii=False), json.dumps(sep)))
            if r != "OK":
                raise DriverError("追加失败 字段=%r -> %s" % (label, r))
            return r
        expr = JS_APPEND_BY_LABEL % (json.dumps(label, ensure_ascii=False),
                                     json.dumps(str(text), ensure_ascii=False),
                                     json.dumps(sep))
        r = self.js(expr)
        if r != "OK":
            raise DriverError("追加失败 字段=%r -> %s" % (label, r))
        return r

    def real_click(self, x, y):
        for typ in ("mousePressed", "mouseReleased"):
            self.c.send("Input.dispatchMouseEvent",
                        {"type": typ, "x": x, "y": y, "button": "left", "clickCount": 1})

    def select(self, label, option_text, search_text=None):
        """真实鼠标展开下拉 -> 真实鼠标点选项 -> 回读显示值校验。"""
        sel = (self.selectors.get("fields") or {}).get(label)
        if not sel:
            raise DriverError("没有配置「%s」的选择器，请重跑页面校准" % label)
        rect = self.js(
            "(function(s){var e=document.querySelector(s);if(!e)return null;"
            "e.scrollIntoView({block:'center'});var r=e.getBoundingClientRect();"
            "return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2});})(%s)"
            % json.dumps(sel))
        if not rect:
            raise DriverError("找不到控件：%s (%s)" % (label, sel))
        p = json.loads(rect)
        self._close_dropdowns()
        probe = JS_FIND_VISIBLE_OPTION % json.dumps(str(option_text), ensure_ascii=False)
        found = None
        for attempt in range(4):
            self.c.send("Input.dispatchMouseEvent",
                        {"type": "mouseMoved", "x": p["x"], "y": p["y"], "button": "none"})
            self.real_click(p["x"], p["y"])
            time.sleep(0.7)
            if search_text and attempt == 0:
                self.c.send("Input.insertText", {"text": str(search_text)})
                time.sleep(0.7)
            found = self.js(probe)
            if found and not str(found).startswith(("NO_DROPDOWN", "NOT_FOUND_IN")):
                break
        if not found or str(found).startswith(("NO_DROPDOWN", "NOT_FOUND_IN")):
            if self.js(JS_SYNTHETIC_OPEN % json.dumps(sel)) == "OK":
                time.sleep(0.7)
                found = self.js(probe)
        if not found or str(found).startswith(("NO_DROPDOWN", "NOT_FOUND_IN")):
            raise DriverError("下拉选项未找到 %r -> %s（字段=%s）" % (option_text, found, label))
        op = json.loads(found)
        self.real_click(op["x"], op["y"])
        time.sleep(0.6)
        shown = self.js(JS_READ_SELECT_TEXT % json.dumps(sel)) or ""
        flat = lambda s: "".join(str(s).split())
        if flat(option_text) not in flat(shown) and flat(shown) not in flat(option_text):
            raise DriverError("选择后回读校验失败 字段=%s 期望=%r 实际=%r" % (label, option_text, shown))
        self._close_dropdowns()
        return shown

    def _close_dropdowns(self):
        """点弹窗标题栏关掉残留下拉；不用 Escape（会连弹窗一起关）。"""
        r = self.js(
            "(function(){var e=document.querySelector('.ant-modal-title')||"
            "document.querySelector('.ant-modal-header');if(!e)return null;"
            "var b=e.getBoundingClientRect();"
            "return JSON.stringify({x:b.x+b.width/2,y:b.y+b.height/2});})()")
        if not r:
            return
        q = json.loads(r)
        self.c.send("Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": q["x"], "y": q["y"], "button": "none"})
        self.real_click(q["x"], q["y"])
        time.sleep(0.35)

    def list_file_inputs(self):
        doc = self.c.send("DOM.getDocument", {"depth": -1, "pierce": True})
        root = doc["root"]["nodeId"]
        res = self.c.send("DOM.querySelectorAll", {"nodeId": root, "selector": "input[type=file]"})
        return root, res.get("nodeIds", [])

    def upload(self, file_path, nth=0):
        if not os.path.isfile(file_path):
            raise DriverError("图片文件不存在：%s" % file_path)
        _root, ids = self.list_file_inputs()
        if not ids:
            raise DriverError("页面上没有 input[type=file]，无法注入图片（可能上传按钮是自定义组件）")
        if nth >= len(ids):
            raise DriverError("file input 序号 %d 越界（共 %d 个）" % (nth, len(ids)))
        self.c.send("DOM.setFileInputFiles", {"files": [os.path.abspath(file_path)], "nodeId": ids[nth]})
        return True

    def green_checks(self):
        return self.js(JS_GREEN_CHECKS)

    def close(self):
        self.c.close()
