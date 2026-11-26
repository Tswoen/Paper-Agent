import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _top_level_packages() -> list[str]:
    """列出 src 下所有带 __init__.py 的一级子包。"""

    src_root = PROJECT_ROOT / "src"
    return sorted(
        f"src.{path.name}"
        for path in src_root.iterdir()
        if path.is_dir() and not path.name.startswith("_") and (path / "__init__.py").exists()
    )


class FirstImportTest(unittest.TestCase):
    """每个包都必须能作为脚本里的第一个 src 导入。

    中文说明：
    应用启动时恰好先导入 src.api，碰巧绕开了包之间的循环导入；但脚本、测试或工具
    完全可能先导入别的包。这里让每个包各自在全新解释器里“第一个被导入”，
    任何一个失败都说明存在依赖导入顺序的循环导入。
    """

    def test_every_top_level_package_can_be_imported_first(self) -> None:
        """逐个包在全新解释器里作为第一个导入，全部必须成功。"""

        modules = _top_level_packages()
        # 守住测试本身：至少要覆盖到出过问题的服务层，避免目录结构调整后测试空转。
        self.assertIn("src.services", modules)

        def run(module: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-c", f"import {module}"],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )

        # 各个导入互不相干，并行执行，避免串行起十几个解释器拖慢整套测试。
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, modules))

        for module, result in zip(modules, results):
            with self.subTest(module=module):
                self.assertEqual(result.returncode, 0, result.stderr.strip()[-600:])


if __name__ == "__main__":
    unittest.main()
