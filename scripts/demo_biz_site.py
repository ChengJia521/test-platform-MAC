"""本地双域演示站点（通用性验证用，不是平台运行时依赖）。

为什么要它：平台的「通用」不能靠文档声明，只能靠**换一个业务域还能不能跑通**
来证明。真实电商/支付站点（淘宝、支付宝）需要账号、有风控、也不允许自动化，
所以这里用两个页面复刻那两个域的**交互形态**：

    /        订单查询  —— 电商域：订单号 + 订单状态 + 日期 + 查询 + 列表 + 分页式导出
    /trade   交易对账  —— 支付域：交易号 + 金额 + 日期 + 查询 + 列表 + 导出

两页的共同点（也正是平台断言要吃的结构，与业务无关）：
  - 带 label 的输入框、下拉、日期控件；
  - role="tab" + aria-selected 的页签；
  - 真 table 结果集、空态文案、非法输入的错误提示（role="alert"）；
  - 导出按钮点击后 toast 告知文件名。

跑法：
    .venv\\Scripts\\python.exe scripts/demo_biz_site.py 8099
    # 然后 base_url = http://127.0.0.1:8099/   或 /trade

刻意不做登录、不做真实后端：这个站点的唯一目的是给「新项目 + 新领域」提供
一个可反复重跑的靶子，验证平台的 recon / 生成 / 执行链路不依赖某个具体项目。
"""

from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_CSS = """
body{font-family:sans-serif;margin:0;padding:18px;color:#222}
h2{margin:0 0 12px}
.form{display:flex;gap:14px;align-items:flex-end;flex-wrap:wrap;margin-bottom:14px}
.field{display:flex;flex-direction:column;gap:4px}
label{font-size:13px;color:#444}
input,select{padding:5px 8px;border:1px solid #bbb;border-radius:4px;min-width:150px}
button{padding:6px 14px;border:1px solid #888;border-radius:4px;background:#f5f5f5;
cursor:pointer}
button.primary{background:#2f6fed;border-color:#2f6fed;color:#fff}
.tabs{display:flex;gap:6px;border-bottom:1px solid #ddd;margin-bottom:12px}
.tab{padding:6px 14px;cursor:pointer;border:1px solid transparent;
border-bottom:none;border-radius:4px 4px 0 0;background:transparent}
.tab[aria-selected="true"]{background:#fff;border-color:#ddd;font-weight:600}
.panel{display:none}.panel.on{display:block}
table{border-collapse:collapse;width:100%;margin-top:8px}
th,td{border:1px solid #ddd;padding:6px 10px;font-size:13px;text-align:left}
th{background:#f7f8fa}
.alert{color:#c0392b;font-size:13px;margin-top:8px;min-height:18px}
.empty{color:#888;font-size:13px;padding:14px 0}
.toast{color:#1e8449;font-size:13px;margin-top:10px;min-height:18px}
"""


def _js(rows_name: str, key_label: str) -> str:
    return """
<script>
var ROWS = %s;
// 缺陷开关（scripts/defect_calibration.py 唯一消费者）：URL ?defects=id,id 生效。
// 干净站（不带该参数）行为与改造前逐字一致；缺陷只改「形态」（校验长度、
// 结果过滤、提示文案），不带任何项目业务词，换项目的缺陷走同一套 id。
var DEFECTS = ((location.search.match(/[?&]defects=([^&]*)/) || [])[1] || '')
  .split(',').filter(Boolean);
function _def(id){ return DEFECTS.indexOf(id) >= 0; }
function showTab(id){
  if(_def('tabpanel')){ return; }
  document.querySelectorAll('.tab').forEach(function(t){
    t.setAttribute('aria-selected', t.dataset.panel === id ? 'true' : 'false');
  });
  document.querySelectorAll('.panel').forEach(function(p){
    p.classList.toggle('on', p.id === id);
  });
}
function render(list){
  var box = document.querySelector('.panel.on .rows');
  var empty = document.querySelector('.panel.on .empty');
  if(!list.length){
    box.innerHTML='';
    empty.textContent = _def('emptytext') ? '无记录' : '暂无数据';
    empty.style.display='block';
    return;
  }
  empty.style.display='none';
  box.innerHTML = list.map(function(r){
    return '<tr>' + r.map(function(c){ return '<td>' + c + '</td>'; }).join('') + '</tr>';
  }).join('');
}
function query(){
  var key = document.getElementById('key').value.trim();
  var st = document.getElementById('state').value;
  var alert = document.getElementById('alert');
  var toast = document.getElementById('toast');
  toast.textContent = '';
  if(!key){
    alert.textContent = _def('requiredmsg') ? '此项为必填内容' : '请输入%s';
    render([]); return;
  }
  var minlen = _def('minlen') ? 2 : 4;
  if(key.length < minlen){ alert.textContent = '%s至少' + minlen + '个字符'; render([]); return; }
  alert.textContent = '';
  var hit = ROWS.filter(function(r){
    return r[0].indexOf(key) >= 0 && (!st || r[2] === st);
  });
  if(_def('noquery')){ hit = ROWS; }
  render(hit);
}
function exportCsv(){
  // 真下载（Blob + a[download]）：真实系统导出的就是这个形态，平台用
  // expect_download 等文件是对的——靶子不能拿 toast 糊弄，否则验的是假链路。
  var key = document.getElementById('key').value.trim() || '全部';
  var name = key + '_对账明细_20261101.csv';
  var blob = new Blob(['id,amount\\n1,100\\n'], {type: 'text/csv'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  document.getElementById('toast').textContent =
      (_def('exporttoast') ? '导出完成：' : '导出成功：') + name;
}
document.querySelectorAll('.tab').forEach(function(t){
  t.addEventListener('click', function(){ showTab(t.dataset.panel); });
});
</script>
""" % (rows_name, key_label, key_label)


_ORDER_ROWS = """[
  ["TB20261101001","无线耳机","已发货","2026-11-01"],
  ["TB20261101002","机械键盘","待付款","2026-11-01"],
  ["TB20261102003","显示器支架","已签收","2026-11-02"]
]"""

_TRADE_ROWS = """[
  ["ALI2026110100001","198.00","支付成功","2026-11-01"],
  ["ALI2026110100002","59.90","已退款","2026-11-01"],
  ["ALI2026110200003","1200.00","支付成功","2026-11-02"]
]"""


def _page(title: str, key_label: str, tabs: tuple[tuple[str, str], ...],
          heads: str, rows_js: str) -> str:
    tab_html = "".join(
        '<div class="tab" role="tab" data-panel="%s" aria-selected="%s">%s</div>'
        % (pid, "true" if i == 0 else "false", name)
        for i, (pid, name) in enumerate(tabs))
    panels = "".join(
        '<div class="panel%s" id="%s"><table><thead><tr>%s</tr></thead>'
        '<tbody class="rows"></tbody></table>'
        '<div class="empty" style="display:none"></div></div>'
        % (" on" if i == 0 else "", pid, heads)
        for i, (pid, _n) in enumerate(tabs))
    return """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>%s</title><style>%s</style></head><body>
<h2>%s</h2>
<div class="form">
  <div class="field"><label for="key">%s</label>
    <input id="key" name="key" placeholder="请输入%s"></div>
  <div class="field"><label for="state">状态</label>
    <select id="state" name="state">
      <option value="">全部</option><option value="支付成功">支付成功</option>
      <option value="已发货">已发货</option><option value="已签收">已签收</option>
      <option value="待付款">待付款</option><option value="已退款">已退款</option>
    </select></div>
  <div class="field"><label for="day">日期</label>
    <input id="day" name="day" type="date" value="2026-11-01"></div>
  <button class="primary" id="query" onclick="query()">查询</button>
  <button id="export" onclick="exportCsv()">导出</button>
</div>
<div class="tabs" role="tablist">%s</div>
<div class="alert" id="alert" role="alert"></div>
%s
<div class="toast" id="toast" role="status"></div>
%s
<script>document.querySelector('.tab').click(); render(ROWS.slice(0, 3));</script>
</body></html>""" % (title, _CSS, title, key_label, key_label, tab_html, panels,
                     _js(rows_js, key_label))


ORDER_PAGE = _page(
    "订单查询", "订单号",
    (("p-list", "订单列表"), ("p-refund", "退款记录")),
    "<th>订单号</th><th>商品</th><th>订单状态</th><th>下单日期</th>",
    _ORDER_ROWS)

TRADE_PAGE = _page(
    "交易对账", "交易号",
    (("p-trade", "交易明细"), ("p-refund", "退款明细")),
    "<th>交易号</th><th>金额</th><th>交易状态</th><th>交易日期</th>",
    _TRADE_ROWS)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):                                   # noqa: N802
        path = self.path.split("?")[0]
        body = TRADE_PAGE if path.rstrip("/").endswith("trade") else ORDER_PAGE
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):                          # 静音，别刷屏
        pass


# 缺陷清单（scripts/defect_calibration.py 的唯一出处）：id → 注入后页面行为。
# 归因交给「哪条用例失败了」，不写「该由哪类用例抓」——后者要预设命名习惯，
# 换项目就串味；干净站基线全过的前提下，任何失败都是真实行为差异。
# 值 = (注入后的行为, 已知宽容点)。宽容点不是漏检：平台**刻意**不把它判成
# 失败（文档措辞与页面措辞不一致不等于缺陷，判死会批量假失败）——校准报告
# 分开列，免得把设计行为当成检测力缺失读。
DEFECTS = {
    "requiredmsg": ("必填提示改成与需求文案不同的一句", "form_error 兜底：措辞不同判过"),
    "minlen": ("关键字最短长度 4 改成 2（边界值失守）", ""),
    "noquery": ("查询条件被忽略，总是返回全部数据", ""),
    "emptytext": ("空态提示文案改成另一种写法", ""),
    "tabpanel": ("页签点击不生效，停在当前面板", ""),
    "exporttoast": ("导出成功提示措辞改掉", ""),
}


def serve(port: int = 0) -> ThreadingHTTPServer:
    """起服务；port=0 由系统分配（测试用），返回已启动的 server。"""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return httpd


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    httpd = serve(port)
    print("订单查询：http://127.0.0.1:%d/" % httpd.server_address[1])
    print("交易对账：http://127.0.0.1:%d/trade" % httpd.server_address[1])
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
