"""登录态复用：storage_state 持久化 + 失效自动重登。

为什么要有它：这套站点登录次数是硬资源（实测第 4 次起限流 12 分钟）。以前只有
「同一个 pytest 进程内共用 context」这一层；跨进程（侦察 → 子集 → 全量，平台
分多次执行）每次都要从头登。现在登录成功把 storage_state 落到
`<项目>/data/ui_storage_state.json`，下次起跑时直接带进 new_context——
登录次数从「每个进程 1 次」收敛到「登录态失效前 0 次」。

失效判定不猜：`_goto` 落地时发现「带了登录态却停在登录页」→ 判失效，删掉缓存
文件、重新登录、重新保存，并留 [storage] 日志（trace/截图由 _goto/_abort_page
的既有失败现场逻辑负责）。

环境变量：UI_STORAGE_STATE 控制落盘路径（默认
`data/projects/<项目>/data/ui_storage_state.json`，由生成器按项目注入）。
不破坏 login_flow：_fill_login/_ensure_login 一行没改，只在成功点挂保存。
"""

from __future__ import annotations

import os

PROJECT = "default"  # 仅作默认占位：生成/执行时一律按项目传参覆盖，别依赖这个值

# ---------------------------------------------------------------- 运行时块
STORAGE_HELPERS = '''
# --------------------------------------------------------------- 登录态复用
UI_STORAGE_STATE = (os.environ.get("UI_STORAGE_STATE") or "").strip()
_STORAGE_LOADED = []     # 本次会话是否复用过登录态（失效检测的判据）
_LOGIN_EVENTS = []       # 真正执行登录的时间点（验收口径：全流程 ≤1 次）


def _load_storage():
    """有持久化登录态就带进 context：文件存在且非空才返回路径。"""
    p = UI_STORAGE_STATE
    if not p:
        return None
    if os.path.isfile(p) and os.path.getsize(p) > 2:
        print("[storage] 复用登录态 %s" % p)
        _STORAGE_LOADED.append(p)
        return p
    return None


def _save_storage(context) -> None:
    """登录成功后落盘 storage_state；失败只打日志，不拦测试。"""
    p = UI_STORAGE_STATE
    if not p or context is None:
        return
    try:
        context.storage_state(path=p)
        print("[storage] 登录态已保存 %s" % p)
    except Exception as e:                         # noqa: BLE001
        print("[storage] 登录态保存失败 %s: %s" % (type(e).__name__, e))


def _drop_storage(reason: str = "") -> None:
    """登录态失效：删缓存文件，避免下一轮继续带坏态空跑。"""
    p = UI_STORAGE_STATE
    if p and os.path.isfile(p):
        try:
            os.remove(p)
            print("[storage] 登录态已失效并删除 %s（%s）" % (p, reason))
        except Exception:                          # noqa: BLE001
            pass
'''


def state_path(project: str, root: str = "") -> str:
    """<项目> 的登录态默认落盘路径（生成器/验收脚本统一从这里取）。"""
    base = root or os.getcwd()
    from core import project_config
    return os.path.join(project_config.project_dir(project), "data",
                        "ui_storage_state.json")
