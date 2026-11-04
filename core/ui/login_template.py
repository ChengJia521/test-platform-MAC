"""注入生成脚本的「登录辅助」代码块（纯字符串模板，不执行）。

2026-10-26 真实站点（`http://172.16.41.212:8086/`）实测出的完整跳转链：

    8086/                              → SPA 守卫 JS 重定向
    8086/login?redirect=/vehicle-query → 站内中转
    erpplus-auth.zgslwl.com/login/oauth/authorize?client_id=…&state=…  → 真正的登录页（Casdoor，标题 ERP+）
    8086/login/callback?code=…         → 回调换 JWT
    8086/vehicle-query                 → 业务页

也就是**用户填的业务地址不是登录页**，登录页在另一个域名上；那页还有两个预填只读框
（应用 HighwayVisualization / 组织 ErpPlus），id 叫 `normal_login_application` /
`normal_login_organization`——含 "login"，用 `input[id*="login"]` 会被骗到，把用户名
写进「应用」框。

这里的三件事必须同时成立，缺一条就登不进去：

1. **跟着跳转走**：绝不写死登录地址（OAuth 的 state 每次不同），由脚本等跳转落定；
2. **等渲染**：OAuth 页是 React 现渲染的，`goto` 返回时密码框还没入 DOM（实测 2.8s
   才出现），所以「找不到密码框」要**轮询等待**，不能一眼定论；
3. **按语义选框**：placeholder/id/name 打分选账号框并排除 应用/组织/验证码；登录是否
   成功**不能只看 URL**——Casdoor 成功后 page.url 仍停在授权页，要看密码框是否消失。

另有一个硬限制（2026-10-26 实测）：同一账号**第 4 次起会被服务端限流**，返回
「登录尝试次数过多，请 N 分钟后重试」。所以登录必须只做一次 —— 由
`headed_fixtures.SHARED_BLOCK` 把 context 提到 session 作用域来保证（headless 也用）。

模板经 `str.replace` 注入，不走 `.format`，所以里面可以写 f-string 的 `{}`；
但**不能出现三引号**，否则会把 HEADER 的字符串劈开。CORE 与 FLOW 顺序拼接，
FLOW 里的函数调用 CORE 里的常量，拼接后同处一个命名空间。
"""

from core.ui.login_blocks import CORE
from core.ui.login_flow import FLOW

LOGIN_HELPERS = CORE + FLOW
