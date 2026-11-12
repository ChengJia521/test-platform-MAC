// ego 侦察补采模板（agent 侧运行）：缺口路由正文快照 + 弹窗字段采集。
// 用法：ego-browser nodejs < scripts/ego_recon_dialogs.mjs（改下面两个常量即可换项目）
// 产物：data/kb/selectors/<项目>/<路由>.html 与 <路由>.dialog.N.html
//       —— page_evidence 的 glob("*.html") 自动纳入，弹窗字段「查无此词」翻成命中。
import { writeFile, mkdir } from "node:fs/promises";

const KB_DIR = "D:/WrokBuddy/搭建全自动化测试平台/Test-Agent/test-platform/data/kb/selectors/冷链物流综合平台";
const BASE = "https://zsl-dev.e6gpshk.com";
const ROUTES = [
  "/system/menu", "/system/role", "/system/user", "/system/role-auth",
  "/system/user-auth", "/operationmanagement/coldchain/vehicle",
  "/register", "/feedback/list", "/feedback/create",
];
const TRIGGERS = ["新增", "新建", "添加", "编辑", "修改"];   // 通用动作词，零业务词

const task = await taskSpace("recon-dialogs-coldchain-20261112");
console.log("space:", task.spaceId);

// 优先接管用户已打开的 zsl-dev 标签页（真实登录态）；没有就用 p1 导航过去
const tabs = await task.tabs();
const hit = tabs.find((t) => (t.url || "").includes(BASE.replace("https://", "")));
const page = hit && hit.label ? task.page(hit.label)
  : hit ? await task.adopt(hit.page) : task.page("p1");
console.log("page:", page.label, "url:", await page.url());

const fnameOf = (r) => (r.replace(/^\/+/, "") || "index").replace(/\//g, "-");
const done = new Set();

for (const route of ROUTES) {
  const fname = fnameOf(route);
  if (done.has(fname)) continue;
  done.add(fname);
  try {
    await page.goto(BASE + route, { timeout: 30000 });
    await page.waitForLoadState("load");
    await page.waitForTimeout(2500);            // SPA 异步渲染缓冲
    const html = await page.evaluate(() => document.documentElement.outerHTML);
    if (html && html.length > 200) {
      await writeFile(`${KB_DIR}/${fname}.html`, html, "utf-8");
      console.log(route, "正文", html.length, "字节");
    }
    // 弹窗：逐个触发按钮点开 → 只读采 outerHTML → Escape 关闭（不下钻、不提交）
    let n = 0;
    for (const trigger of TRIGGERS) {
      if (n >= 3) break;
      const clicked = await page.evaluate((w) => {
        const b = [...document.querySelectorAll("button")]
          .find((x) => (x.innerText || "").trim() === w && !x.disabled);
        if (!b) return 0;
        b.click();
        return 1;
      }, trigger);
      if (!clicked) continue;
      let dlg = null;
      try {
        dlg = await page.waitForSelector(".el-dialog, .ant-modal, [role=dialog]",
          { state: "visible", timeout: 5000 });
      } catch { /* 该词无弹窗（跳转/提示）→ 下一个触发词 */ }
      if (!dlg) continue;
      await page.waitForTimeout(800);           // 弹窗内容异步挂载
      const dhtml = await page.evaluate(() => {
        const ds = [...document.querySelectorAll(".el-dialog, .ant-modal, [role=dialog]")]
          .filter((d) => { const r = d.getBoundingClientRect(); return r.width > 80 && r.height > 60; });
        return ds.map((d) => d.outerHTML);
      });
      for (const h of dhtml.slice(0, 3)) {
        n += 1;
        await writeFile(`${KB_DIR}/${fname}.dialog.${n}.html`, h, "utf-8");
      }
      console.log(route, "弹窗", n, "份（触发词:", trigger + "）");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(500);
    }
  } catch (e) {
    console.log(route, "失败:", String(e).slice(0, 100));
  }
}
console.log("done:", [...done].join(", "));
await task.finish({ keep: [] });
