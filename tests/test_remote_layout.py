"""Regression coverage for temporary display configuration and recovery."""
from copy import deepcopy
from importlib import import_module
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

def output(mode,position,priority,**values):
    return {'enabled':True,'mode':mode,'position':position,'scale':1,'rotation':'none',
            'priority':priority,'mirror':'','hdr':False,'wcg':False,'vrr':2,**values}


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global layout
        directory = str(Path(__file__).resolve().parents[1]/'sources')
        sys.path.append(directory)
        cls.addClassCleanup(sys.path.remove,directory)
        layout = import_module('remote_layout')

    def setUp(self):
        self.current = {
            'DP-1':output([3840,2160,60],[0,0],1),
            'DP-2':output([1920,1080,144],[1920,0],2),
            'HDMI-A-1':{**output([1920,1080,60],[0,0],3),'mirror':'DP-1'},
        }
        self.modes = {
            'DP-1':{'1':[3840,2160,60],'2':[2560,1440,60],'3':[1920,1080,60],'4':[1280,720,60]},
            'DP-2':{'5':[1920,1080,144]},
            'HDMI-A-1':{'6':[1920,1080,60]},
        }

    def test_phone_tablet_and_desktop_choose_an_advertised_mode(self):
        configs = [
            layout.adaptive_plan(self.current,self.modes,data) for data in (
                (390,844,3,True,True),(820,1180,2,True,True),(1440,900,1,False,False),
            )
        ]
        for config in configs:
            self.assertEqual([name for name,row in config.items() if row['enabled']],['DP-1'])
            self.assertIn(config['DP-1']['mode'],self.modes['DP-1'].values())
            self.assertFalse(any(row['mirror'] for row in config.values()))
            self.assertIn('output.HDMI-A-1.mirror.none',layout.changes(self.current,config,self.modes))
        self.assertNotEqual(configs[0]['DP-1']['scale'],configs[-1]['DP-1']['scale'])
        self.assertEqual(self.current['DP-1']['mode'],[3840,2160,60])

    def test_profile_validates_connected_outputs_and_supported_modes(self):
        saved = {'outputs':{'DP-1':{'enabled':False},'DP-2':{
            'enabled':True,'primary':True,'mode':'1920x1080@144','scale':1.5,'hdr':True}}}
        plan = layout.profile_plan(self.current,self.modes,saved,lambda *_: {'DP-2':(0,0)})
        self.assertEqual(plan['DP-2']['position'],[0,0])
        self.assertTrue(plan['DP-2']['hdr'])
        self.assertEqual(plan['DP-2']['priority'],1)
        self.assertFalse(plan['HDMI-A-1']['mirror'])
        self.assertNotIn('priority',saved['outputs']['DP-2'])
        saved['outputs']['DP-2']['mode'] = '1920x1080@67'
        with self.assertRaisesRegex(ValueError,'no longer available'):
            layout.profile_plan(self.current,self.modes,saved,lambda *_: {})
        del self.current['DP-2']
        with self.assertRaisesRegex(ValueError,'disconnected'):
            layout.profile_plan(self.current,self.modes,saved,lambda *_: {})

    def test_rollback_preserves_user_changes_and_handles_disconnected_outputs(self):
        applied = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
        live = deepcopy(applied)
        live['DP-1']['scale'] = 1.75
        live.pop('DP-2')
        fields = layout.restore_fields(live,self.current,applied)
        result,pending = layout.recovery_target(live,self.modes,self.current,fields)
        self.assertEqual(result['DP-1']['scale'],1.75)
        self.assertEqual(result['DP-1']['mode'],self.current['DP-1']['mode'])
        self.assertTrue(result['HDMI-A-1']['enabled'])
        self.assertEqual(result['HDMI-A-1']['mirror'],'DP-1')
        self.assertNotIn('DP-2',result)
        self.assertEqual(pending,{'DP-2'})

    def test_recovery_keeps_token_when_kde_cannot_apply(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            controller = layout.Layout(None,lambda: 'wayland')
            applied = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
            record = {'version':1,'original':self.current,'applied':applied}
            path.touch()
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(layout.access,'read',return_value=record),
                  patch.object(layout,'write_journal'),
                  patch.object(controller,'snapshot',return_value=({},applied,self.modes)),
                  patch.object(controller,'settled',return_value=({},applied,self.modes)),
                  patch.object(controller,'invoke',side_effect=ValueError('KDE not ready'))):
                with self.assertRaisesRegex(ValueError,'KDE not ready'):
                    controller.restore()
                self.assertTrue(path.exists())

    def test_partial_apply_recovers_changes_before_a_stream_can_start(self):
        desired = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
        observed = deepcopy(desired)
        observed['DP-1']['scale'] = 1.75
        fields = layout.restore_fields(observed,self.current,desired,verified=False)
        recovered,pending = layout.recovery_target(observed,self.modes,self.current,fields)
        self.assertEqual(recovered,self.current)
        self.assertFalse(pending)

    def test_missing_output_cannot_confirm_a_rollback(self):
        observed = deepcopy(self.current)
        observed.pop('DP-2')
        self.assertFalse(layout.verified_layout(observed,self.current))
        _,pending = layout.recovery_target(observed,self.modes,self.current,{})
        self.assertEqual(pending,{'DP-2'})
        observed = deepcopy(self.current)
        observed['DP-2']['scale'] = 1.5
        self.assertFalse(layout.verified_layout(observed,self.current))

    def test_recovery_leaves_original_intact_until_capture_stops(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            path.write_text('saved original')
            controller = layout.Layout(None,lambda: 'wayland')
            def still_capturing():
                raise ValueError('Capture is still active')
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(controller,'snapshot') as snapshot):
                with self.assertRaisesRegex(ValueError,'Capture is still active'):
                    controller.restore(still_capturing)
                snapshot.assert_not_called()
                self.assertEqual(path.read_text(),'saved original')

    def test_new_mode_can_keep_output_active_without_losing_recovery(self):
        live = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
        live['DP-2']['mode'] = None
        modes = deepcopy(self.modes)
        modes['DP-2'] = {'9':[1920,1080,120]}
        fields = layout.restore_fields(live,self.current,live)
        recovered,pending = layout.recovery_target(live,modes,self.current,fields)
        self.assertTrue(recovered['DP-2']['enabled'])
        self.assertEqual(recovered['DP-2']['mode'],[1920,1080,120])
        self.assertEqual(pending,{'DP-2'})

    def test_recovery_can_reenable_original_outputs_if_all_went_inactive(self):
        desired = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
        observed = deepcopy(desired)
        for row in observed.values():
            row.update(enabled=False,priority=0)
        fields = layout.restore_fields(observed,self.current,desired)
        recovered,pending = layout.recovery_target(observed,self.modes,self.current,fields)
        self.assertEqual(recovered,self.current)
        self.assertFalse(pending)

    def test_gamescope_does_not_run_kscreen_commands(self):
        controller = layout.Layout(None,lambda: 'game')
        with patch.object(controller,'snapshot') as snapshot:
            self.assertIn('Using the current configuration',controller.apply('adaptive',{}))
            with self.assertRaisesRegex(ValueError,'KDE Wayland'):
                controller.apply('profile',{})
            self.assertEqual(controller.options(),{'adaptive':False,'profiles':[]})
            snapshot.assert_not_called()
