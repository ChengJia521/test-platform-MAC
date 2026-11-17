"""Web 层静态外观：Linear 风 CSS 与页面骨架片段（从 app2.py 拆出）。

只放**静态字符串**，不放逻辑：app2 这个文件承担了全部路由与视图函数，已经
超 4000 行；外观类的样式改一次要在大文件里翻两百行，挪出来互不干扰。

视觉口径（2026-11-13 定稿，参考 VoltAgent/awesome-design-md 的 linear.app 规范）：
- 近黑画布 #010102 + 四档灰阶表面（surface-1~4）靠发丝边框分层，不用阴影/发光
- 单一强调色 薰衣草蓝 #5e6ad2（只用于主按钮、链接强调、焦点环、品牌字）
- 字体走系统栈（Inter / SF Pro Display 回退，中文 PingFang SC / 微软雅黑）
- 标题负字距、卡片 12px 圆角、按钮/输入框 8px、标签/徽章 4~6px
- 刻意去掉：扫描线动画、网格光晕、HUD 角标、按钮外发光——这些是原赛博风"显脏"的根源
"""

# ---- Linear 设计令牌（集中声明，下方 CSS 直接引用，改色只动这里）----
CANVAS = "#010102"          # 画布：近黑带极淡蓝调
SURFACE_1 = "#0f1011"       # 卡片 / 面板
SURFACE_2 = "#141516"       # 悬停 / 选中抬升
SURFACE_3 = "#18191a"       # 三级背景 / 子导航
SURFACE_4 = "#191a1b"       # 最深抬升
HAIRLINE = "#23252a"         # 卡片 / 分割发丝线
HAIRLINE_STRONG = "#34343a"  # 输入框焦点环 / 强边框
INK = "#f7f8f8"             # 标题与强调正文
INK_MUTED = "#d0d6e0"       # 次级文字
INK_SUBTLE = "#8a8f98"      # 三级文字 / 占位
INK_TERTIARY = "#62666d"     # 禁用 / 脚注
PRIMARY = "#5e6ad2"         # 薰衣草蓝 主强调
PRIMARY_HOVER = "#828fff"   # 悬停
PRIMARY_FOCUS = "#5e69d1"   # 焦点环
SUCCESS = "#27a644"          # 语义成功绿（唯一语义色）
ERROR = "#eb5757"            # 语义错误红（平台状态需要，克制使用）
AMBER = "#e8c46a"            # 提示 / 警告（功能色，非装饰）

CSS = """\
:root{
 --canvas:#010102;--s1:#0f1011;--s2:#141516;--s3:#18191a;--s4:#191a1b;
 --hair:#23252a;--hair-s:#34343a;--ink:#f7f8f8;--ink-m:#d0d6e0;
 --ink-s:#8a8f98;--ink-t:#62666d;--pri:#5e6ad2;--pri-h:#828fff;
 --pri-f:#5e69d1;--ok:#27a644;--err:#eb5757;--amb:#e8c46a}
*{box-sizing:border-box}
body{font-family:-apple-system,system-ui,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;
 margin:0;padding:0;background:var(--canvas);color:var(--ink);font-size:13px;
 -webkit-font-smoothing:antialiased}
a{color:var(--pri);text-decoration:none}
a:hover{text-decoration:underline}
/* 左侧固定导航：内容区在右，不再把 9 个入口挤在顶栏 */
.app{display:flex;min-height:100vh}
.side{width:210px;flex:0 0 210px;background:var(--canvas);
 border-right:1px solid var(--hair);padding:18px 12px;
 display:flex;flex-direction:column;position:sticky;top:0;height:100vh}
.side .logo{font-weight:600;font-size:15px;letter-spacing:-.3px;
 color:var(--ink);padding:0 12px 14px;border-bottom:1px solid var(--hair);
 margin-bottom:12px}
.side nav{display:flex;flex-direction:column;gap:2px;flex:1}
.side nav a{padding:9px 12px;border-radius:7px;color:var(--ink-s);
 text-decoration:none;font-size:13px;display:flex;align-items:center;gap:8px}
.side nav a:hover{background:var(--s2);color:var(--ink);text-decoration:none}
.side nav a.on{background:var(--s2);color:var(--ink);font-weight:600}
.side nav a.paused{opacity:.55;cursor:not-allowed}
.side .foot{border-top:1px solid var(--hair);padding-top:10px}
.main{flex:1;min-width:0}
.topbar{background:var(--canvas);border-bottom:1px solid var(--hair);
 padding:0 24px;display:flex;align-items:center;justify-content:flex-end;
 height:52px}
/* 旧顶栏：report iframe 等独立页仍可能用到 */
.top{background:var(--canvas);border-bottom:1px solid var(--hair);
 padding:0 24px;display:flex;align-items:center;gap:4px;height:52px;
 position:sticky;top:0;z-index:9}
.top .logo{font-weight:600;font-size:15px;margin-right:20px;color:var(--ink);
 letter-spacing:-.3px}
.top a:not(.btn){padding:6px 14px;border-radius:6px;color:var(--ink-s);
 text-decoration:none;font-size:13px}
.top a:not(.btn):hover{background:var(--s2);color:var(--ink);text-decoration:none}
.top a.on{background:var(--s2);color:var(--ink);font-weight:600}
.wrap{max-width:1260px;margin:0 auto;padding:20px 24px}
/* 标题：负字距，无发光 */
h1{font-size:19px;margin:0 0 3px;color:var(--ink);font-weight:600;letter-spacing:-.4px}
.sub{color:var(--ink-s);font-size:12.5px;margin-bottom:16px}
/* 卡片：灰阶表面 + 发丝边框 + 顶部极淡高光，无 HUD 角标无阴影 */
.card{background:var(--s1);border:1px solid var(--hair);border-radius:12px;
 padding:16px;margin-bottom:14px;position:relative;
 box-shadow:inset 0 1px 0 rgba(255,255,255,.025)}
h2{font-size:15px;margin:0 0 12px;padding-bottom:7px;color:var(--ink);font-weight:600;
 letter-spacing:-.2px;border-bottom:1px solid var(--hair)}
table{border-collapse:collapse;width:100%;font-size:12.5px}
.tbl-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;margin-top:10px;border-radius:10px}
.tbl-wrap table{min-width:760px}
input[type=text],input[type=number],input[type=url],select{max-width:100%}
textarea{max-width:100%}
input[type=checkbox],input[type=radio]{accent-color:var(--pri)}
input[type=file]{font-size:12px;color:var(--ink-s)}
input[type=file]::file-selector-button{background:var(--s2);color:var(--ink-m);
 border:1px solid var(--hair);border-radius:6px;padding:5px 10px;margin-right:8px;
 font-size:12px;font-family:inherit;cursor:pointer}
input[type=file]::file-selector-button:hover{background:var(--s3);color:var(--ink);border-color:var(--hair-s)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
@media(max-width:900px){
 .grid2{grid-template-columns:1fr}
 .wrap{padding:14px 12px}
 body{font-size:13px}
 .top{height:auto;flex-wrap:wrap;padding:8px 12px;gap:2px}
 .top .logo{margin-right:10px}
 .top a:not(.btn){padding:5px 9px;font-size:12.5px}
 .side{width:64px;flex-basis:64px;padding:14px 6px}
 .side .logo{font-size:0;padding:0 0 12px;text-align:center}
 .side .logo::after{content:"☰";font-size:18px}
 .side nav a{font-size:0;justify-content:center;padding:10px 0}
 .side nav a::before{content:attr(data-icon);font-size:16px}
 .side .foot a{font-size:11px;text-align:center;display:block;overflow:hidden;white-space:nowrap}
 table{font-size:12px}
 th,td{padding:6px 7px}
}
@media(max-width:600px){
 .kpis{grid-template-columns:repeat(2,1fr)}
 .bar label{width:100%}
 .bar label input,.bar label select{width:100%}
}
th{background:var(--s2);color:var(--ink-m);padding:7px 9px;text-align:left;
 border-bottom:1px solid var(--hair)}
td{border-bottom:1px solid var(--hair);padding:7px 9px;vertical-align:top;color:var(--ink-m)}
tr:nth-child(even) td{background:rgba(255,255,255,.02)}
tr:hover td{background:var(--s2)}
/* 按钮：主按钮薰衣草填充，次按钮灰阶描边；统一 8px 圆角、无外发光 */
.btn{display:inline-block;padding:7px 15px;border:1px solid transparent;
 border-radius:8px;text-decoration:none;font-size:13px;cursor:pointer;
 color:#fff;font-weight:500;background:var(--pri);transition:background .12s}
.btn:hover{background:var(--pri-h);text-decoration:none}
.btn.gray{background:var(--s1);color:var(--ink);border:1px solid var(--hair);font-weight:500}
.btn.gray:hover{background:var(--s2);color:var(--ink);border-color:var(--hair-s)}
.btn.green{background:var(--s1);color:#5fd07e;border:1px solid rgba(39,166,68,.45);font-weight:500}
.btn.green:hover{background:rgba(39,166,68,.12);color:#5fd07e}
.btn.red{background:var(--s1);color:var(--err);border:1px solid rgba(235,87,87,.45);font-weight:500}
.btn.red:hover{background:rgba(235,87,87,.12);color:var(--err)}
.btn[disabled]{background:var(--s3);color:var(--ink-t);
 border:1px solid var(--hair);cursor:not-allowed;font-weight:500}
.btn.sm{padding:4px 10px;font-size:12px}
select,input[type=text],input[type=number],input[type=url]{font-size:13px;
 padding:6px 8px;border-radius:8px;border:1px solid var(--hair);
 background:var(--s1);color:var(--ink)}
select option{background:var(--s1);color:var(--ink)}
textarea{width:100%;font-size:12px;border:1px solid var(--hair);border-radius:8px;
 padding:6px;background:var(--s1);color:var(--ink)}
/* 焦点环：2px 薰衣草蓝 @50% —— 平台唯一的"彩色"出现处之一 */
select:focus,input[type=text]:focus,input[type=number]:focus,input[type=url]:focus,
textarea:focus{border-color:var(--pri-f);outline:none;
 box-shadow:0 0 0 2px rgba(94,106,210,.5)}
.tag{display:inline-block;padding:1px 7px;border-radius:6px;font-size:11px;
 margin-right:4px;border:1px solid var(--hair);background:var(--s2);color:var(--ink-s)}
.tag.enum{background:rgba(94,106,210,.12);border-color:rgba(94,106,210,.45);color:#aab4f0}
.tag.pattern{background:rgba(232,196,106,.1);border-color:rgba(232,196,106,.4);color:var(--amb)}
.tag.text{background:rgba(138,143,152,.1);border-color:rgba(138,143,152,.35);color:var(--ink-s)}
.pill{display:inline-block;border:1px solid var(--hair);border-radius:9999px;
 padding:2px 9px;margin:2px 4px 2px 0;font-size:12px;font-weight:600;
 background:var(--s2);color:var(--ink-m)}
.pill .n{font-weight:400;color:var(--ink-s);margin-left:3px}
.hint{color:var(--ink-s);font-size:12px;line-height:1.6}
.sample{background:var(--s2);border-left:3px solid var(--hair-s);
 padding:5px 9px;font-size:11.5px;color:var(--ink-s);margin-top:4px;white-space:pre-wrap}
.note{background:rgba(232,196,106,.08);border:1px solid rgba(232,196,106,.4);
 border-radius:8px;padding:7px 10px;font-size:12px;color:var(--amb);margin-top:7px}
.ok{background:rgba(39,166,68,.1);border:1px solid rgba(39,166,68,.45);
 border-radius:8px;padding:7px 10px;font-size:12px;color:#5fd07e;margin-top:7px}
.err{background:rgba(235,87,87,.1);border:1px solid rgba(235,87,87,.45);
 border-radius:8px;padding:7px 10px;font-size:12px;color:var(--err);margin-top:7px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
 gap:12px;margin-bottom:14px}
.kpi{background:var(--s1);border:1px solid var(--hair);border-radius:12px;
 padding:14px 16px;position:relative;box-shadow:inset 0 1px 0 rgba(255,255,255,.025)}
.kpi b{display:block;font-size:24px;margin-bottom:3px;color:var(--ink);font-weight:600;letter-spacing:-.5px}
.kpi span{color:var(--ink-s);font-size:12px}
.date-grp{border:1px solid var(--hair);border-radius:12px;background:var(--s1);
 margin-bottom:10px}
.date-hd{padding:11px 14px;cursor:pointer;display:flex;justify-content:space-between;
 align-items:center;font-size:13px}
.date-hd:hover{background:var(--s2)}
.date-hd b{font-size:14px;color:var(--ink)}
.date-body{display:none;border-top:1px solid var(--hair);padding:10px 14px}
.file-row{display:flex;justify-content:space-between;align-items:center;
 padding:7px 0;border-bottom:1px solid var(--hair)}
.file-row:last-child{border-bottom:none}
.chk{display:flex;gap:8px;align-items:flex-start;padding:9px 0;border-bottom:1px solid var(--hair)}
.chk:last-child{border-bottom:none}
.chk input{margin-top:3px}
.chk .t{font-weight:600;margin-bottom:2px;color:var(--ink)}
.chk .r{color:var(--ink-s);font-size:11.5px}
.chk .src{display:inline-block;margin-right:8px;padding:0 6px;border-radius:4px;
 color:#aab4f0;border:1px solid rgba(94,106,210,.45);font-size:11px;line-height:16px}
.sec-title{font-size:13px;font-weight:600;margin:14px 0 8px;color:var(--ink-m)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:900px){.grid2{grid-template-columns:1fr}}
/* 报告工具条 + 报告 iframe 容器（铺满导航以下，外层不滚动） */
.rpt-page{margin:-20px -24px -20px;height:calc(100vh - 52px);display:flex;
 flex-direction:column;overflow:hidden}
.rpt-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;
 flex-wrap:wrap;height:30px;padding:0 24px;flex:0 0 30px}
.rpt-bar.tall{flex:0 0 38px;height:38px;border-bottom:1px solid var(--hair)}
.rpt-title{font-size:15px;font-weight:600;color:var(--ink);letter-spacing:-.3px}
.rpt-acts{display:flex;gap:8px;align-items:center}
.card.rpt-frame{padding:0;overflow:hidden;margin-bottom:0;border-radius:0;
 border-left:0;border-right:0;border-bottom:0;background:var(--s1)}
::-webkit-scrollbar{width:9px;height:9px}
::-webkit-scrollbar-track{background:var(--canvas)}
::-webkit-scrollbar-thumb{background:var(--hair-s);border-radius:5px}
::-webkit-scrollbar-thumb:hover{background:#454752}

/* 步骤条（用例生成 / UI自动化 共用） */
.steps{display:flex;gap:8px;margin-bottom:16px;flex-wrap:wrap}
.step{display:flex;align-items:center;gap:7px;padding:8px 14px;border-radius:9999px;
 font-size:13px;border:1px solid var(--hair);background:var(--s1);color:var(--ink-s)}
.step .n{width:19px;height:19px;border-radius:50%;background:var(--s3);
 color:var(--ink-m);font-size:11.5px;font-weight:600;display:inline-flex;
 align-items:center;justify-content:center}
.step.on{border-color:var(--pri);background:rgba(94,106,210,.14);color:var(--ink);font-weight:600}
.step.on .n{background:var(--pri);color:#fff}
.step.done .n{background:var(--ok);color:#fff}
.step.dis{opacity:.45;cursor:not-allowed}
a.step:hover{text-decoration:none;border-color:var(--hair-s)}
"""
