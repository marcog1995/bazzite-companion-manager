"""Decky's mapping pages use the same preferences and mappings as the Manager."""
from contextlib import nullcontext
import runpy
import unittest
from unittest.mock import Mock, patch

from build_release import SRC_DIR


class DeckyMappingsTests(unittest.TestCase):
    def test_initial_preference_and_manual_navigation_leave_mappings_untouched(self):
        bridge = runpy.run_path(str(SRC_DIR/'decky/bazzitecompanionmanager/bridge.py'))
        kinds = bridge['KINDS']
        manager = Mock()
        manager.controller_config_lock.side_effect = nullcontext
        manager.preferred_controller.return_value = 'dualshock4'
        manager.CONTROLLER_LABELS = dict(zip(kinds,kinds))
        manager.controller_order.return_value = ['dualshock4','steam','xbox','dualsense']
        bindings = {kind:[{'name':kind,'action':'fixture'}] for kind in kinds}
        manager.controller_bindings.side_effect = bindings.__getitem__
        manager.get_controller.side_effect = lambda kind: {
            'actions':[], 'bindings':bindings[kind], 'buttons':[], 'installed':True,
            'reader':True, 'service':'active',
        }
        manager.CONTROLLER.minimum_hold_ms.return_value = 100
        manager.ALIASES.alias_listing.return_value = {}
        manager.selectable_actions.return_value = []
        manager.controller_reference_entries.side_effect = lambda kind,*args,**kwargs: bindings[kind]
        namespace = bridge['run'].__globals__
        with patch.dict(namespace,{'manager_module':lambda:manager}):
            editor = bridge['run']('get',{})
            reference = bridge['run']('reference',{})
            self.assertEqual(editor['which'],'dualshock4')
            self.assertEqual(reference['preferredController'],'dualshock4')
            self.assertEqual(reference['controllerOrder'][0],'dualshock4')
            self.assertEqual(reference['sections']['dualshock4']['entries'],bindings['dualshock4'])
            self.assertEqual(bridge['run']('get',{'which':'xbox'})['bindings'],bindings['xbox'])
            manager.preferred_controller.return_value = 'dualsense'
            self.assertEqual(bridge['run']('get',{})['which'],'dualsense')
            self.assertEqual(bridge['run']('reference',{})['preferredController'],'dualsense')
            with self.assertRaisesRegex(ValueError,'Unsupported controller'):
                bridge['run']('get',{'which':'auto'})
        manager.save_controller.assert_not_called()
        manager.set_preferred_controller.assert_not_called()
