"""声明式造数（data-factory）：配置 → 数据文件 → 铺底/清理。

对外入口集中在 builder（seed/clean/status）；spec 负责配置加载与校验。
"""

from core.data_factory import builder, spec  # noqa: F401
from core.data_factory.builder import clean, ensure_seed, seed, status  # noqa: F401
from core.data_factory.spec import SpecError, load_config  # noqa: F401
