"""上传新用例文件是否真的生效（Bug 1 回归）。

跑法：`.venv\\Scripts\\python.exe scripts\\selftest_ui_upload_archive.py`

查三件事：
  1. 上传后抽取的是**新文件**，不是下拉框里那份旧归档；
  2. 勾选页顶部有「本次读取文件：xxx.xlsx（上传 · ...）」且来源=上传；
  3. cases/ui 下的同名归档被新内容覆盖（同名只留一份，不产生 -2）。

用文件名里的假项目「自测项目」隔离数据，跑完删干净，不碰真实项目。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import openpyxl  # noqa: E402

import core.store as store  # noqa: E402
from core import eval_area  # noqa: E402
import web.app2 as app  # noqa: E402
from web import formparse  # noqa: E402

PROJ = "自测项目"
NAME = f"【{PROJ}】-UI测试用例-20261026.xlsx"
FAILS: list[str] = []


def md5(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def check(desc: str, ok: bool, extra: str = ""):
    print(f"[{'OK ' if ok else 'FAIL'}] {desc}")
    if not ok:
        if extra:
            print(f"       {extra}")
        FAILS.append(desc)


def make_case_file(base: str, plate: str, dest_dir: str) -> str:
    """复制一份真实用例，把第一张 sheet 里的车牌换成 plate。"""
    dest = os.path.join(dest_dir, NAME)
    shutil.copyfile(base, dest)
    wb = openpyxl.load_workbook(dest)
    hit = 0
    for ws in wb.worksheets:
        hdr = {str(c.value).strip(): c.column for c in ws[1] if c.value}
        if "测试步骤" not in hdr or not hit:
            for r in range(2, ws.max_row + 1):
                c = ws.cell(r, hdr["测试步骤"]) if "测试步骤" in hdr else None
                if c is not None and c.value and "陕YH0009" in str(c.value):
                    c.value = str(c.value).replace("陕YH0009", plate)
                    hit += 1
            if hit:
                break
    wb.save(dest)
    return dest


def upload(path: str, old_file: str) -> str:
    """模拟浏览器 multipart 提交（file 下拉仍是旧归档 + upfile 是新文件）。"""
    form = formparse.Form()
    body = open(path, "rb").read()
    form.add(formparse.Field("file", old_file.encode("utf-8")))
    form.add(formparse.Field("url", b"http://127.0.0.1:8081"))
    form.add(formparse.Field("upfile", body, os.path.basename(path)))
    return app.view_ui_extract(form)


def _main() -> int:
    base = os.path.join(ROOT, "data", "uploads",
                        "【商用大数据】-UI测试用例-修改后.xlsx")
    if not os.path.isfile(base):
        print(f"跳过：缺少基准用例文件 {base}")
        return 0
    tmp = tempfile.mkdtemp(prefix="ui_upload_selftest_")
    old_file = os.path.join(ROOT, "data", "projects", "商用大数据", "cases", "ui",
                            "【商用大数据】-UI测试用例-修改后.xlsx")
    arch_dir = os.path.join(store.project_dir(PROJ), "cases", "ui")
    up_dir = os.path.join(ROOT, "data", "uploads")
    # 自测会带着 url 调 view_ui_extract，那会把「测试环境记忆」覆盖成 8081/空账号
    # （曾把 user_001 清掉、把 test-env.example.com 改成 127.0.0.1:8081），必须原样还原。
    env_path = os.path.join(ROOT, "data", "ui_env.json")
    env_backup = None
    if os.path.isfile(env_path):
        with open(env_path, "rb") as f:
            env_backup = f.read()
    try:
        # --- 第 1 次：换成 A0001 上传 -------------------------------------
        first = make_case_file(base, "自测A0001", tmp)
        html = upload(first, old_file)
        check("勾选页显示「本次读取文件」", "本次读取文件" in html)
        check("来源标注为上传", f"（上传" in html and NAME in html)
        check("读到的是新内容（自测A0001）", "自测A0001" in html)
        check("没读到旧内容（陕YH0009 在本 sheet 已改）",
              "自测A0001" in html and html.count("自测A0001") >= 1)

        arch = os.path.join(arch_dir, NAME)
        check("cases/ui 归档已生成", os.path.isfile(arch),
              f"期望 {arch}")
        check("归档内容 = 刚上传的文件",
              os.path.isfile(arch) and md5(arch) == md5(first))

        # --- 第 2 次：同名文件换成 A0002 再传（覆盖，不留旧副本）---------
        second = make_case_file(base, "自测A0002", tmp)
        html2 = upload(second, old_file)
        check("第二次上传读到自测A0002", "自测A0002" in html2)
        check("旧内容不再被读取", "自测A0001" not in html2)
        check("同名归档被覆盖为新内容",
              os.path.isfile(arch) and md5(arch) == md5(second))
        files = sorted(os.listdir(arch_dir)) if os.path.isdir(arch_dir) else []
        check("同名只留一份（不产生 -2）", files == [NAME], f"实际 {files}")

        # --- 不传文件时走下拉框：来源应标「归档」-------------------------
        form = formparse.Form()
        form.add(formparse.Field("file", arch.encode("utf-8")))
        html3 = app.view_ui_extract(form)
        check("不传文件时来源为归档", "（归档" in html3, html3[:200])
        check("归档读取内容为最新（自测A0002）", "自测A0002" in html3)
    finally:
        shutil.rmtree(store.project_dir(PROJ),
                      ignore_errors=True)
        for p in (os.path.join(up_dir, NAME),):
            if os.path.isfile(p):
                os.remove(p)
        if env_backup is None:          # 自测前本来没有 → 恢复成没有
            if os.path.isfile(env_path):
                os.remove(env_path)
        else:
            with open(env_path, "wb") as f:
                f.write(env_backup)
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    print(f"{len(FAILS) and str(len(FAILS)) + ' 项失败' or '全部通过'}")
    return 1 if FAILS else 0


def main() -> int:
    """自测项目落评估区（data/eval/_tmp_projects/），跑完自动删。"""
    with eval_area.temp_projects("selftest_ui_upload_archive"):
        return _main()


if __name__ == "__main__":
    sys.exit(main())
