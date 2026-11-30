"""价投分析技能：材料组装、结果写回远程。不访问模型和外网。"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import valuation_skills as skills


def analysis():
    def value(number, **extra):
        return {
            "value": number, "status": "ok", "missing": [],
            "inputs": [{"key": "net_profit", "label": "归母净利润", "value": 200.0,
                        "items": [{"code": "A20058", "name": "归属于母公司股东的净利润", "value": 200.0}]}],
            **extra,
        }

    return {
        "id": 7, "security_name": "贵州茅台", "ticker_code": "600519.SH", "currency": "CNY",
        "preliminary": {
            "market_label": "A股", "currency": "CNY", "amount_unit": "元",
            "periods": [{"label": "2025年报"}, {"label": "2024年报"}],
            "indicators": [
                {"id": "roe", "name": "ROE", "unit": "%", "formula": "f", "note": "n",
                 "values": [value(20.0), value(18.0)]},
                {"id": "quick_ratio", "name": "速动比", "unit": "x", "formula": "f", "note": "",
                 "values": [value(None, status="missing_inputs", missing=["存货"]), value(2.5)]},
            ],
        },
    }


class ValuationSkillTests(unittest.IsolatedAsyncioTestCase):
    def test_prompts_live_in_the_shared_skills_directory(self):
        self.assertEqual(skills.SKILL_DIR, Path(__file__).resolve().parents[3] / "skills" / "analysis-service" / "company-service" / "valuation-tang-service")
        for name in (skills.SKILL_INDICATOR, skills.SKILL_OVERALL):
            prompt = skills.system_prompt(name)
            for key in ("rating", "summary", "analysis", "highlights", "risks", "follow_up"):
                self.assertIn(key, prompt)
            # 两个技能后面都接同一张评价表：现金流画像的八种类型和两种结论。
            for word in ("妖精型", "老母鸡型", "蛮牛型", "奶牛型", "骗吃骗喝型", "混吃等死型", "赌徒型", "大出血型",
                         "总分", "继续深入分析", "不建议投资"):
                self.assertIn(word, prompt)
        with self.assertRaisesRegex(ValueError, "未找到价投分析技能"):
            skills.load_skill("missing")

    def test_overall_payload_lists_every_indicator_with_input_amounts(self):
        skill, payload = skills.build_payload(analysis(), None)
        self.assertEqual(skill, skills.SKILL_OVERALL)
        self.assertEqual(payload["company"], {
            "name": "贵州茅台", "ticker_code": "600519.SH", "market": "A股", "currency": "CNY", "amount_unit": "元",
        })
        self.assertEqual([item["id"] for item in payload["indicators"]], ["roe", "quick_ratio"])
        self.assertEqual(payload["indicators"][0]["values"], [
            {"period": "2025年报", "value": 20.0, "inputs": {"归母净利润": 200.0}},
            {"period": "2024年报", "value": 18.0, "inputs": {"归母净利润": 200.0}},
        ])
        self.assertEqual(payload["indicators"][1]["values"][0], {
            "period": "2025年报", "value": None, "unavailable": "缺少存货", "inputs": {"归母净利润": 200.0},
        })

    def test_single_payload_carries_inputs_and_other_indicators(self):
        skill, payload = skills.build_payload(analysis(), "roe")
        self.assertEqual(skill, skills.SKILL_INDICATOR)
        first = payload["indicator"]["values"][0]
        self.assertEqual(first["inputs"], [{
            "name": "归母净利润", "value": 200.0,
            "items": [{"name": "归属于母公司股东的净利润", "value": 200.0}],
        }])
        self.assertEqual([item["id"] for item in payload["other_indicators"]], ["quick_ratio"])
        self.assertNotIn("inputs", payload["other_indicators"][0]["values"][1])

    def test_payload_requires_preliminary_and_known_indicator(self):
        with self.assertRaisesRegex(ValueError, "请先完成初步分析"):
            skills.build_payload({"id": 1, "preliminary": {}}, None)
        with self.assertRaisesRegex(ValueError, "指标不存在"):
            skills.build_payload(analysis(), "nope")

    async def test_result_is_saved_remotely(self):
        seen = {}

        async def model(system, user):
            seen["system"], seen["user"] = system, json.loads(user)
            yield {"type": "thinking", "text": "想"}
            yield {"type": "result", "thinking": "想", "raw": json.dumps({
                "rating": "优秀", "summary": "盈利能力强", "analysis": "ROE 20%。",
                "highlights": ["高 ROE", ""], "risks": "不是列表", "extra": 1,
            })}

        saved = {"id": 7, "ai": {"items": {"roe": {"rating": "优秀", "summary": "盈利能力强", "updated_at": "t"}}}}
        with patch.object(skills, "_remote", side_effect=[analysis(), saved]) as remote, \
             patch.object(skills, "_complete", model), patch.object(skills, "model_name", return_value="m"):
            events = [event async for event in skills.iter_tang_analyze_events(7, "roe")]
        self.assertEqual(events[0], {"type": "thinking", "text": "想"})
        self.assertEqual(seen["system"], skills.system_prompt(skills.SKILL_INDICATOR))
        done = events[-1]
        self.assertEqual((done["type"], done["indicator_id"], done["model_name"]), ("done", "roe", "m"))
        self.assertEqual(done["result"]["updated_at"], "t")
        self.assertEqual(done["analysis"], saved)
        self.assertEqual(seen["user"]["indicator"]["id"], "roe")
        self.assertEqual(remote.call_args_list[0].args, ("GET", "/api/analysis/tang/analyses/7"))
        method, path, body = remote.call_args_list[1].args
        self.assertEqual((method, path), ("PUT", "/api/analysis/tang/analyses/7/ai"))
        self.assertEqual(body["indicator_id"], "roe")
        self.assertEqual(body["result"], {
            "rating": "优秀", "summary": "盈利能力强", "analysis": "ROE 20%。",
            "highlights": ["高 ROE"], "risks": [], "follow_up": [],
        })

    async def test_overall_uses_overall_skill_and_key(self):
        async def model(system, user):
            yield {"type": "result", "thinking": "", "raw": '{"summary": "值得继续研究"}'}

        saved = {"id": 7, "ai": {"overall": {"summary": "值得继续研究"}}}
        with patch.object(skills, "_remote", side_effect=[analysis(), saved]) as remote, \
             patch.object(skills, "_complete", model):
            events = [event async for event in skills.iter_tang_analyze_events(7)]
        self.assertEqual(events[-1]["indicator_id"], "overall")
        self.assertEqual(events[-1]["result"], {"summary": "值得继续研究"})
        self.assertEqual(remote.call_args_list[1].args[2]["indicator_id"], "overall")

    async def test_remote_error_precedes_model_and_empty_answer_is_rejected(self):
        with patch.object(skills, "_remote", side_effect=ValueError("分析记录不存在。")), \
             patch.object(skills, "_complete") as model:
            with self.assertRaisesRegex(ValueError, "分析记录不存在"):
                _ = [event async for event in skills.iter_tang_analyze_events(1)]
        model.assert_not_called()

        async def empty(system, user):
            yield {"type": "result", "thinking": "", "raw": '{"rating": "优秀"}'}

        with patch.object(skills, "_remote", side_effect=[analysis()]) as remote, patch.object(skills, "_complete", empty):
            with self.assertRaisesRegex(ValueError, "没有给出解析内容"):
                _ = [event async for event in skills.iter_tang_analyze_events(7)]
        self.assertEqual(remote.call_count, 1)


if __name__ == "__main__":
    unittest.main()
