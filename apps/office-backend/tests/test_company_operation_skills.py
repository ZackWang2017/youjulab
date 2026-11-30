import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import company_operation_skills as skills


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def test_mirrored_prompts(self):
        self.assertTrue(str(skills.SKILL_DIR).endswith("skills/analysis-service/company-service/operation-service"))
        for name in ("assumptions", "institution", "deviation"):
            self.assertTrue((skills.SKILL_DIR / (name + ".md")).is_file())

    def test_institution_requires_verifiable_numbers_and_unit(self):
        point = {"row_id": "r", "value": 1200000000, "raw_number": "12", "unit": "亿元", "evidence": "收入预测12亿元"}
        skills.validate_institution({"points": [point]}, "收入预测12亿元", {"r"})
        for changed in ({**point, "value": 12}, {**point, "evidence": "不存在的收入12亿元"}, {**point, "row_id": "x"}):
            with self.assertRaises(ValueError):
                skills.validate_institution({"points": [changed]}, "收入预测12亿元", {"r"})

    async def test_unauthorized_data_never_reaches_model(self):
        with patch.object(skills, "_remote", side_effect=ValueError("无权访问")), patch.object(skills, "_complete") as model:
            with self.assertRaises(ValueError):
                _ = [e async for e in skills.iter_operation_events({"analysis_id": 1, "action": "assumptions"})]
            model.assert_not_called()

    async def test_deviation_empty_comparables_do_not_call_model(self):
        with patch.object(skills, "_remote", side_effect=[{"snapshot": {}}, {"items": []}]), patch.object(skills, "_complete") as model:
            with self.assertRaisesRegex(ValueError, "尚无可比较"):
                _ = [e async for e in skills.iter_operation_events({"analysis_id": 1, "action": "deviation", "forecast_id": 2})]
            model.assert_not_called()
