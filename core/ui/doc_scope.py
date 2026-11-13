"""同源文档集合：主文档 + 同源 iframe（含嵌套）。

为什么单独成模块：侦察采集、弹窗快照、执行层定位/点击/取值，六七个脚本都要
「在哪个文档里找控件」这一件事。各写一份的后果是口径漂移——真机已经踩过一次
（写值按 label 包含、回读按 form-item 文本，同一个字段两套结论，查了半宿）。

跨域 iframe 的 contentDocument 访问会抛安全异常，只能跳过。调用方据此判
「需人工 / 证据不全」，**绝不当成「页面上没有这个控件」**——那是两回事。
"""

from __future__ import annotations

DOCS_JS = ("const DOCS=(()=>{const out=[document];"
           "const walk=(d)=>{let fs=[];"
           "try{fs=[...d.querySelectorAll('iframe,frame')]}catch(e){return}"
           "for(const f of fs){try{const cd=f.contentDocument;"
           "if(cd&&cd.documentElement&&out.indexOf(cd)<0){out.push(cd);walk(cd);}}"
           "catch(e){}}};"
           "walk(document);return out;})();")

__all__ = ["DOCS_JS"]
