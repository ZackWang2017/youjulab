"""Remote information skill tests; no local news tables or live network."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import information_skills as skills

class InformationSkillTests(unittest.IsolatedAsyncioTestCase):
    def test_prompts_live_in_the_shared_skills_directory(self):
        self.assertEqual(skills.SKILL_DIR, Path(__file__).resolve().parents[3] / 'skills' / 'information-skills')
        for name in skills.KEYWORD_SKILLS.values():
            self.assertIn('keywords', skills.load_skill(name))
        self.assertIn('summary', skills.load_skill('item-analysis'))

    async def test_impact_only_updates_allowed_remote_items(self):
        async def model(*args):
            yield {'type':'result','raw':json.dumps({'items':[{'id':1,'impact':'利好'},{'id':999,'impact':'invented'}]}),'thinking':''}
        with patch.object(skills,'_remote',side_effect=[{'items':[{'id':1,'title':'News'}]},{'id':1}]) as remote, patch.object(skills,'_complete',model):
            events=[e async for e in skills.iter_impact_events(4)]
        self.assertEqual(events[-1]['items'],[{'id':1}])
        self.assertEqual(remote.call_count,2)
        self.assertEqual(remote.call_args.args[:2],('PUT','/api/information/items/1/impact'))

    async def test_remote_ownership_error_precedes_model(self):
        with patch.object(skills,'_remote',side_effect=ValueError('资讯不存在')),patch.object(skills,'_complete') as model:
            with self.assertRaisesRegex(ValueError,'资讯不存在'):
                _=[e async for e in skills.iter_analyze_events(1)]
        model.assert_not_called()

    async def test_review_is_saved_remotely(self):
        async def model(*args):
            yield {'type':'result','raw':'{"content":"Review","sentiment":"中性","items":[]}','thinking':''}
        with patch.object(skills,'_remote',side_effect=[{'items':[],'group':{'id':2}},{'date':'2026-11-21'},{'content':'Review'}]) as remote,patch.object(skills,'_complete',model):
            events=[e async for e in skills.iter_review_events(2)]
        self.assertEqual(events[-1]['review']['content'],'Review')
        self.assertEqual(remote.call_args.args[:2],('POST','/api/information/groups/2/reviews'))

if __name__ == '__main__':
    unittest.main()
