# -*- coding: utf-8 -*-
"""全模块导入冒烟测试 —— 在启动前证明「每个模块都能 import」。

目的：杜绝「代码里 import 了某个依赖，但 requirements.txt 漏写」这类问题。
典型案例：ETF 动量轮动模块引用了 numpy / pandas，但 requirements.txt 一度没写，
Docker 镜像 build 完一触发动量接口就 ModuleNotFoundError。

用法：
    python tests_imports.py      # 遍历 data_sources / services / agent / routes 全部模块
退出码 0 = 全部可导入；1 = 有模块导入失败（打印具体异常）。

说明：
- 刻意不导入 app.py：导入它会启动后台调度器线程并初始化 secret key，有副作用，
  不适合放进纯导入自检。app.py 自身的依赖链已被各被导入模块间接覆盖。
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PACKAGES = ("strategy", "data_sources", "services", "agent", "routes")


def discover(package: str) -> list[str]:
    """返回包下所有模块名（含子模块，按名排序）。"""
    pkg = importlib.import_module(package)
    names = [m.name for m in pkgutil.walk_packages(pkg.__path__, prefix=package + ".")]
    names.sort()
    return names


def main() -> int:
    failures: list[tuple[str, str]] = []
    ok_count = 0

    # 顶层配置模块也纳入（不含 app.py，见文件头说明）
    for name in ("config",):
        try:
            importlib.import_module(name)
            ok_count += 1
            print(f"OK    {name}")
        except Exception as e:  # noqa: BLE001 - 冒烟测试要兜住一切导入异常
            failures.append((name, repr(e)))
            print(f"FAIL  {name} -> {type(e).__name__}: {e}")

    for package in PACKAGES:
        try:
            modules = discover(package)
        except Exception as e:  # noqa: BLE001
            failures.append((package, repr(e)))
            print(f"FAIL  {package} (包发现失败) -> {type(e).__name__}: {e}")
            continue
        for name in modules:
            try:
                importlib.import_module(name)
                ok_count += 1
                print(f"OK    {name}")
            except Exception as e:  # noqa: BLE001
                failures.append((name, repr(e)))
                print(f"FAIL  {name} -> {type(e).__name__}: {e}")

    print("\n" + "=" * 60)
    print(f"通过 {ok_count} 个模块，失败 {len(failures)} 个模块")
    if failures:
        print("\n失败明细：")
        for name, err in failures:
            print(f"  - {name}: {err}")
        print("\n提示：请确认对应依赖已写入 requirements.txt 并已安装。")
        return 1
    print("ALL IMPORTS OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
