"""跨仓联调在未安装宿主时只补齐插件导入需要的日志接口。"""

import sys
from importlib.util import find_spec
from types import ModuleType
from unittest.mock import Mock


if "astrbot" not in sys.modules and find_spec("astrbot") is None:
    # pytest 不会自动加载另一个仓库的 tests/conftest.py。
    # 仅提供 logger，让插件自己的兼容层处理其余宿主接口。
    package = ModuleType("astrbot")
    package.__path__ = []
    api = ModuleType("astrbot.api")
    api.logger = Mock(
        spec_set=["debug", "info", "warning", "warn", "error", "critical", "exception"]
    )
    package.api = api
    sys.modules["astrbot"] = package
    sys.modules["astrbot.api"] = api
