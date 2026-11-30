"""打包态应能从 _MEIPASS 读取外部 Agent skill 模板；WorkBuddy 包为 .skill zip。"""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skills import list_skills, render_skill, skill_template_path


class SkillTemplatePathTests(unittest.TestCase):
    def test_frozen_uses_meipass_template(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "youju-skills" / "SKILL.md"
            target.parent.mkdir(parents=True)
            target.write_text("# frozen skill\n__ACCESS_TOKEN__\n__OFFICE_BASE_URL__\n", encoding="utf-8")
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(root), create=True):
                self.assertEqual(skill_template_path("youju-skills/SKILL.md"), target)

    def test_dev_uses_repo_template(self):
        path = skill_template_path("youju-skills/SKILL.md")
        self.assertTrue(path.is_file())
        self.assertEqual(path.name, "SKILL.md")

    def test_catalog_includes_workbuddy(self):
        ids = {item["id"] for item in list_skills()}
        self.assertEqual(ids, {"office", "workbuddy"})

    def test_workbuddy_skill_is_zip_with_placeholders_replaced(self):
        payload, filename, media = render_skill("workbuddy", "tok-workbuddy")
        self.assertEqual(filename, "youjulab.zip")
        self.assertEqual(media, "application/zip")
        self.assertIsInstance(payload, (bytes, bytearray))
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
            self.assertIn("SKILL.md", names)
            self.assertIn("scripts/youju_office.py", names)
            self.assertIn("references/api.md", names)
            skill = archive.read("SKILL.md").decode("utf-8")
            script = archive.read("scripts/youju_office.py").decode("utf-8")
        self.assertIn("tok-workbuddy", skill)
        self.assertNotIn("__ACCESS_TOKEN__", skill)
        self.assertNotIn("__OFFICE_BASE_URL__", skill)
        self.assertIn("tok-workbuddy", script)
        self.assertIn("name: youjulab", skill)


if __name__ == "__main__":
    unittest.main()
