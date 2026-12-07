import unittest

from src.graph.reply_node import _build_final_markdown
from src.graph.writing_node import _references_markdown


class ReferenceMarkdownTests(unittest.TestCase):
    def setUp(self):
        self.references = [
            {"index": 1, "citation": "作者甲. 第一条参考文献[J]. 2026."},
            {"index": 2, "citation": "作者乙. 第二条参考文献[EB/OL]. 2025."},
        ]

    def test_reference_entries_use_paragraph_breaks(self):
        text = _references_markdown(self.references)

        self.assertEqual(
            text,
            "[1] 作者甲. 第一条参考文献[J]. 2026.\n\n[2] 作者乙. 第二条参考文献[EB/OL]. 2025.",
        )

    def test_final_markdown_uses_paragraph_breaks(self):
        text = _build_final_markdown(
            topic="测试主题",
            writing_report={"sections": [], "abstract": "", "references": self.references},
        )

        self.assertIn(
            "## 参考文献\n\n[1] 作者甲. 第一条参考文献[J]. 2026.\n\n[2] 作者乙. 第二条参考文献[EB/OL]. 2025.",
            text,
        )


if __name__ == "__main__":
    unittest.main()
