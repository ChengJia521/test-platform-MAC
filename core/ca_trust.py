"""让 urllib 在 macOS 上验得过 HTTPS 证书（导入即生效，无需调用）。

Windows 用系统证书库，没事；macOS 上 python.org 版与它建的 venv 都不带根证书，
`urlopen` 直接 `SSL: CERTIFICATE_VERIFY_FAILED`，表现为「AI 功能全部失败但配置没
错」——2026-11-04 Mac 适配时踩到。certifi 已是 requests 的依赖，不用新增包。

**只在 darwin 生效（2026-11-05 修）**：`SSL_CERT_FILE` 一设，urllib 的信任锚就
从系统证书库换成了 certifi bundle（Windows 实测 36 → 144 个）。公网更稳，但
**内网自签 CA 不在 certifi 里**，原本能连的内网 HTTPS 会断——它只是 mac 的补丁，
不该改其他平台的证信任行为。
"""
import os
import sys

try:
    if sys.platform == "darwin":
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:      # 极简环境没装 certifi：不改环境，行为同改前
    pass
