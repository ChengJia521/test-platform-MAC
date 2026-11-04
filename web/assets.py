"""Web 层静态外观：赛博风 CSS 与页面骨架片段（从 app2.py 拆出）。

只放**静态字符串**，不放逻辑：app2 这个文件承担了全部路由与视图函数，已经
超 4000 行；外观类的样式改一次要在大文件里翻两百行，挪出来互不干扰。
视觉口径（用户定稿）：深空底 + 青/品红双光晕 + 7s 扫描线，导出报告另走白底。
"""

CSS = """\
*{box-sizing:border-box}
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
 margin:0;padding:0;background:#03050a;color:#e6f6ff;font-size:13px}
/* 深空底：青色细网格 + 顶部青光晕 + 底部品红微光 */
body::before{content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;
 background:
  radial-gradient(ellipse 55% 38% at 15% 0%,rgba(0,240,255,.16),transparent),
  radial-gradient(ellipse 50% 35% at 95% 100%,rgba(255,45,149,.14),transparent),
  repeating-linear-gradient(0deg,rgba(0,240,255,.05) 0 1px,transparent 1px 40px),
  repeating-linear-gradient(90deg,rgba(0,240,255,.05) 0 1px,transparent 1px 40px)}
/* 扫描线：每 7s 从上到下扫过，pointer-events:none 不挡点击 */
body::after{content:"";position:fixed;left:0;right:0;height:140px;z-index:1;
 pointer-events:none;
 background:linear-gradient(180deg,transparent,rgba(0,240,255,.10),transparent);
 animation:cyberscan 7s linear infinite}
@keyframes cyberscan{0%{top:-140px}100%{top:100%}}
a{color:#8ff3ff}
.top{background:rgba(6,10,20,.75);backdrop-filter:blur(12px);
 border-bottom:1px solid rgba(0,240,255,.3);padding:0 24px;display:flex;
 align-items:center;gap:4px;height:52px;position:sticky;top:0;z-index:9}
.top .logo{font-weight:700;font-size:15px;margin-right:20px;color:#eaffff;
 letter-spacing:1px;text-shadow:0 0 10px rgba(0,240,255,.6)}
.top a:not(.btn){padding:6px 14px;border-radius:6px;color:#8fb6cc;
 text-decoration:none;font-size:13px}
.top a:not(.btn):hover{background:rgba(0,240,255,.12);color:#eaffff}
.top a.on{background:rgba(0,240,255,.18);color:#00f0ff;font-weight:600;
 text-shadow:0 0 10px rgba(0,240,255,.8)}
.wrap{max-width:1260px;margin:0 auto;padding:20px 24px}
h1{font-size:19px;margin:0 0 3px;color:#eaffff;letter-spacing:1.5px;
 text-shadow:0 0 14px rgba(0,240,255,.6)}
.sub{color:#8fb6cc;font-size:12.5px;margin-bottom:16px}
.card{background:rgba(10,16,28,.62);border:1px solid rgba(0,240,255,.35);
 border-radius:8px;padding:16px;margin-bottom:14px;position:relative;
 backdrop-filter:blur(10px);box-shadow:0 0 24px rgba(0,240,255,.12)}
/* HUD 角标：左上青、右下品红 */
.card::before{content:"";position:absolute;top:-1px;left:-1px;width:22px;height:22px;
 border-top:2px solid #00f0ff;border-left:2px solid #00f0ff;
 border-top-left-radius:8px;filter:drop-shadow(0 0 5px #00f0ff)}
.card::after{content:"";position:absolute;bottom:-1px;right:-1px;width:22px;height:22px;
 border-bottom:2px solid #ff2d95;border-right:2px solid #ff2d95;
 border-bottom-right-radius:8px;filter:drop-shadow(0 0 5px #ff2d95)}
h2{font-size:15px;margin:0 0 12px;padding-bottom:7px;color:#8ff3ff;
 border-bottom:1px solid rgba(0,240,255,.2)}
table{border-collapse:collapse;width:100%;font-size:12.5px}
.tbl-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;margin-top:10px;
 border-radius:8px}
.tbl-wrap table{min-width:760px}
input[type=text],input[type=number],input[type=url],select{max-width:100%}
textarea{max-width:100%}
input[type=checkbox],input[type=radio]{accent-color:#00f0ff}
input[type=file]{font-size:12px;color:#8fb6cc}
input[type=file]::file-selector-button{background:rgba(6,12,22,.7);color:#8ff3ff;
 border:1px solid rgba(0,240,255,.3);border-radius:6px;padding:5px 10px;margin-right:8px;
 font-size:12px;font-family:inherit;cursor:pointer}
input[type=file]::file-selector-button:hover{background:rgba(0,240,255,.14);
 border-color:#00f0ff;color:#eaffff}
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
 table{font-size:12px}
 th,td{padding:6px 7px}
}
@media(max-width:600px){
 .kpis{grid-template-columns:repeat(2,1fr)}
 .bar label{width:100%}
 .bar label input,.bar label select{width:100%}
}
th{background:rgba(0,240,255,.1);color:#8ff3ff;padding:7px 9px;text-align:left;
 border-bottom:1px solid #00f0ff}
td{border-bottom:1px solid rgba(0,240,255,.12);padding:7px 9px;vertical-align:top;
 color:#d8ecf5}
tr:nth-child(even) td{background:rgba(0,240,255,.04)}
tr:hover td{background:rgba(0,240,255,.08)}
.btn{display:inline-block;padding:7px 15px;border:1px solid transparent;
 border-radius:6px;text-decoration:none;font-size:13px;cursor:pointer;
 color:#03050a;font-weight:700;
 background:linear-gradient(135deg,#00f0ff,#ff2d95);
 box-shadow:0 0 22px rgba(0,240,255,.55);transition:.15s}
.btn:hover{transform:translateY(-1px);box-shadow:0 0 28px rgba(255,45,149,.6)}
.btn.gray{background:rgba(6,12,22,.6);color:#8fb6cc;
 border:1px solid rgba(0,240,255,.3);font-weight:400;box-shadow:none}
.btn.gray:hover{background:rgba(0,240,255,.12);color:#eaffff;
 border-color:#00f0ff;box-shadow:0 0 12px rgba(0,240,255,.25)}
.btn.green{background:rgba(6,12,22,.6);color:#34d399;
 border:1px solid rgba(52,211,153,.5);font-weight:400;box-shadow:none}
.btn.green:hover{background:rgba(52,211,153,.14);color:#34d399;
 box-shadow:0 0 12px rgba(52,211,153,.25)}
.btn.red{background:rgba(6,12,22,.6);color:#ff5c7a;
 border:1px solid rgba(255,92,122,.5);font-weight:400;box-shadow:none}
.btn.red:hover{background:rgba(255,92,122,.14);color:#ff5c7a;
 box-shadow:0 0 12px rgba(255,92,122,.25)}
.btn[disabled]{background:rgba(18,24,36,.7);color:#5d7a90;
 border:1px solid rgba(0,240,255,.15);cursor:not-allowed;box-shadow:none;font-weight:400}
.btn.sm{padding:4px 10px;font-size:12px}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
select,input[type=text],input[type=number],input[type=url]{font-size:13px;
 padding:6px 8px;border-radius:6px;border:1px solid rgba(0,240,255,.3);
 background:rgba(6,12,22,.7);color:#e6f6ff}
select option{background:#0a1120;color:#e6f6ff}
textarea{width:100%;font-size:12px;border:1px solid rgba(0,240,255,.3);
 border-radius:6px;padding:6px;background:rgba(6,12,22,.7);color:#e6f6ff}
select:focus,input[type=text]:focus,input[type=number]:focus,input[type=url]:focus,
textarea:focus{border-color:#00f0ff;box-shadow:0 0 12px rgba(0,240,255,.4);outline:none}
.tag{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;
 margin-right:4px;border:1px solid rgba(0,240,255,.3);background:rgba(0,240,255,.1);
 color:#8ff3ff}
.tag.enum{background:rgba(0,240,255,.12);border-color:rgba(0,240,255,.45);color:#8ff3ff}
.tag.pattern{background:rgba(232,196,106,.1);border-color:rgba(232,196,106,.45);
 color:#e8c46a}
.tag.text{background:rgba(143,182,204,.1);border-color:rgba(143,182,204,.3);
 color:#8fb6cc}
.pill{display:inline-block;border:1px solid rgba(0,240,255,.3);border-radius:12px;
 padding:2px 9px;margin:2px 4px 2px 0;font-size:12px;font-weight:600;
 background:rgba(0,240,255,.08);color:#8ff3ff}
.pill .n{font-weight:400;color:#8fb6cc;margin-left:3px}
.hint{color:#8fb6cc;font-size:12px;line-height:1.6}
.sample{background:rgba(6,12,22,.55);border-left:3px solid rgba(0,240,255,.45);
 padding:5px 9px;font-size:11.5px;color:#8fb6cc;margin-top:4px;white-space:pre-wrap}
.note{background:rgba(232,196,106,.1);border:1px solid rgba(232,196,106,.4);
 border-radius:6px;padding:7px 10px;font-size:12px;color:#e8c46a;margin-top:7px}
.ok{background:rgba(52,211,153,.1);border:1px solid rgba(52,211,153,.45);
 border-radius:6px;padding:7px 10px;font-size:12px;color:#34d399;margin-top:7px}
.err{background:rgba(255,92,122,.1);border:1px solid rgba(255,92,122,.45);
 border-radius:6px;padding:7px 10px;font-size:12px;color:#ff5c7a;margin-top:7px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
 gap:12px;margin-bottom:14px}
.kpi{background:rgba(10,16,28,.62);border:1px solid rgba(0,240,255,.35);
 border-radius:8px;padding:14px 16px;position:relative;backdrop-filter:blur(10px);
 box-shadow:0 0 24px rgba(0,240,255,.12)}
.kpi::before{content:"";position:absolute;top:-1px;left:-1px;width:16px;height:16px;
 border-top:2px solid #00f0ff;border-left:2px solid #00f0ff;
 border-top-left-radius:8px;filter:drop-shadow(0 0 5px #00f0ff)}
.kpi::after{content:"";position:absolute;bottom:-1px;right:-1px;width:16px;height:16px;
 border-bottom:2px solid #ff2d95;border-right:2px solid #ff2d95;
 border-bottom-right-radius:8px;filter:drop-shadow(0 0 5px #ff2d95)}
.kpi b{display:block;font-size:24px;margin-bottom:3px;color:#00f0ff;
 text-shadow:0 0 16px rgba(0,240,255,.6)}
.kpi span{color:#8fb6cc;font-size:12px}
.date-grp{border:1px solid rgba(0,240,255,.35);border-radius:8px;
 background:rgba(10,16,28,.62);margin-bottom:10px;backdrop-filter:blur(10px)}
.date-hd{padding:11px 14px;cursor:pointer;display:flex;justify-content:space-between;
 align-items:center;font-size:13px}
.date-hd:hover{background:rgba(0,240,255,.08)}
.date-hd b{font-size:14px;color:#eaffff}
.date-body{display:none;border-top:1px solid rgba(0,240,255,.2);padding:10px 14px}
.file-row{display:flex;justify-content:space-between;align-items:center;
 padding:7px 0;border-bottom:1px solid rgba(0,240,255,.12)}
.file-row:last-child{border-bottom:none}
.chk{display:flex;gap:8px;align-items:flex-start;padding:9px 0;
 border-bottom:1px solid rgba(0,240,255,.12)}
.chk:last-child{border-bottom:none}
.chk input{margin-top:3px}
.chk .t{font-weight:600;margin-bottom:2px}
.chk .r{color:#8fb6cc;font-size:11.5px}
.chk .src{display:inline-block;margin-right:8px;padding:0 6px;border-radius:3px;
 color:#00f0ff;border:1px solid rgba(0,240,255,.35);font-size:11px;line-height:16px}
.sec-title{font-size:13px;font-weight:600;margin:14px 0 8px;color:#8ff3ff}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:900px){.grid2{grid-template-columns:1fr}}
/* 报告工具条 + 报告 iframe 容器（铺满导航以下，外层不滚动） */
.rpt-page{margin:-20px -24px -20px;height:calc(100vh - 52px);display:flex;
 flex-direction:column;overflow:hidden}
.rpt-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;
 flex-wrap:wrap;height:30px;padding:0 24px;flex:0 0 30px}
.rpt-bar.tall{flex:0 0 38px;height:38px;border-bottom:1px solid rgba(0,240,255,.2)}
.rpt-title{font-size:15px;font-weight:700;color:#eaffff;letter-spacing:1.5px;
 text-shadow:0 0 12px rgba(0,240,255,.6)}
.rpt-acts{display:flex;gap:8px;align-items:center}
.card.rpt-frame{padding:0;overflow:hidden;margin-bottom:0;border-radius:0;
 border-left:0;border-right:0;border-bottom:0;background:rgba(10,16,28,.62);
 flex:1 1 auto;min-height:0}
.card.rpt-frame::before,.card.rpt-frame::after{display:none}
::-webkit-scrollbar{width:9px;height:9px}
::-webkit-scrollbar-track{background:rgba(6,12,22,.5)}
::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#00f0ff,#ff2d95);
 border-radius:5px}

/* 步骤条（用例生成 / UI自动化 共用） */
.steps{display:flex;gap:8px;margin-bottom:16px;flex-wrap:wrap}
.step{display:flex;align-items:center;gap:7px;padding:8px 14px;border-radius:20px;
 font-size:13px;border:1px solid rgba(0,240,255,.3);background:rgba(10,16,28,.62);
 color:#8fb6cc}
.step .n{width:19px;height:19px;border-radius:50%;background:rgba(0,240,255,.12);
 color:#8ff3ff;font-size:11.5px;font-weight:700;display:inline-flex;
 align-items:center;justify-content:center}
.step.on{border-color:#00f0ff;background:rgba(0,240,255,.14);color:#00f0ff;
 font-weight:600;box-shadow:0 0 16px rgba(0,240,255,.3)}
.step.on .n{background:#00f0ff;color:#03050a}
.step.done .n{background:#34d399;color:#03050a}
.step.dis{opacity:.45;cursor:not-allowed}
a.step:hover{text-decoration:none;border-color:#00f0ff}
"""
