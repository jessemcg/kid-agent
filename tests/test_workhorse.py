import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kid_agent._model_store import Endpoint
from kid_agent.model_settings import resolve
from kid_agent.settings import Preferences


class Workhorse(unittest.TestCase):
    def test_updates_only_selected_active_role_and_can_restore(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp+'/config', 'XDG_STATE_HOME': tmp+'/state'}):
            old = {'provider':'one','model':'chat'}
            new = {'provider':'two','model':'router/chat'}
            prefs = Preferences(tutor='one/chat', builder='one/chat', builder_thinking='high')
            prefs.save()
            path = Path(tmp)/'config/kid-agent/settings.json'
            raw = json.loads(path.read_bytes()); raw['future'] = {'keep':True}; path.write_text(json.dumps(raw)); before=path.read_bytes()
            endpoint = Endpoint('kid-agent',resolve)
            inspected=endpoint.execute('inspect',{})
            self.assertEqual([s['slot_id'] for s in inspected['slots']],['tutor','builder'])
            self.assertEqual(inspected['inactive_slots'][0]['slot_id'],'planner')
            plan=endpoint.execute('preview',dict(source=old,target=new,slot_ids=['tutor']))
            self.assertEqual(path.read_bytes(),before)
            endpoint.execute('apply',dict(plan_id=plan['plan_id'],plan_binding=plan['plan_binding'],expected_revision=plan['baseline_revision']))
            self.assertEqual(json.loads(path.read_bytes()),{**raw,'tutor':'two/router/chat'})
            endpoint.execute('rollback',dict(operation_id=plan['plan_id'],plan_binding=plan['plan_binding']))
            self.assertEqual(path.read_bytes(),before)
