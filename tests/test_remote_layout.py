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

    def test_new_boot_reconciles_equivalent_original_without_modeset(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            path.touch()
            original = deepcopy(self.current)
            original['DP-1']['modeId'] = 'old'
            observed = deepcopy(original)
            observed['DP-1'].update(mode=[3840,2160,60.0004],scale=1.0001,modeId='new')
            for row in observed.values():
                row['priority'] += 10
            observed = dict(reversed(list(observed.items())))
            controller = layout.Layout(None,lambda: 'wayland')
            record = {'version':4,'boot':'previous-boot','original':original,'attempts':{'old':['attempt']}}
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(layout.access,'read',return_value=record),
                  patch.object(controller,'snapshot',return_value=({},observed,self.modes)),
                  patch.object(controller,'settled',return_value=({},observed,self.modes)),
                  patch.object(controller,'invoke') as invoke):
                self.assertTrue(controller.restore(reconcile_only=True))
                self.assertFalse(path.exists())
                invoke.assert_not_called()
            observed['DP-1']['hdr'] = True
            self.assertFalse(layout.original_is_active(observed,original))

    def test_reboot_restores_original_even_after_kwin_loads_different_geometry(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            path.touch()
            observed = deepcopy(self.current)
            observed['DP-1']['scale'] = 1.5
            observed['DP-2']['position'] = [0,200]
            observed['HDMI-A-1']['vrr'] = None
            restored = deepcopy(self.current)
            restored['HDMI-A-1']['vrr'] = None
            temporary = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
            record = {'version':4,'boot':'previous-boot','original':self.current,'applied':temporary,
                      'attempts':{'previous-boot':['old']}}
            controller = layout.Layout(None,lambda: 'wayland')
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(layout.access,'read',return_value=record),
                  patch.object(layout,'write_journal'),
                  patch.object(controller,'snapshot',return_value=({},observed,self.modes)),
                  patch.object(controller,'settled',side_effect=[
                      ({},observed,self.modes),({},restored,self.modes)]),
                  patch.object(controller,'invoke') as invoke):
                self.assertTrue(controller.restore())
                self.assertFalse(path.exists())
                self.assertIn('output.DP-1.scale.1',invoke.call_args.args[1])
                self.assertIn('output.DP-2.position.1920,0',invoke.call_args.args[1])
                self.assertFalse(any('HDMI-A-1.vrrpolicy' in arg for arg in invoke.call_args.args[1]))
                self.assertNotIn('previous-boot',record['attempts'])

    def test_verified_manual_profile_retires_journal_only_after_success(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            path.touch()
            controller = layout.Layout(None,lambda: 'wayland')
            before = ({},self.current,self.modes)
            wanted = {'outputs':{'DP-1':{'enabled':True,'mode':'3840x2160@60','scale':1.5}}}
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(controller,'snapshot',return_value=before),
                  patch.object(controller,'settled',side_effect=[before,ValueError('not verified'),before]),
                  patch.object(controller,'invoke') as invoke):
                with self.assertRaisesRegex(ValueError,'not verified'):
                    controller.apply_profile(wanted,lambda *_: {},lambda: None)
                self.assertTrue(path.exists())
                wanted['outputs']['DP-1']['scale'] = 1
                self.assertFalse(controller.apply_profile(wanted,lambda *_: {},lambda: None))
                self.assertFalse(path.exists())
                invoke.assert_called_once()

    def test_explicit_recovery_retry_resets_attempt_budget_and_keeps_snapshot(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal.json'
            controller = layout.Layout(None,lambda: 'wayland')
            applied = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
            record = {'version':3,'session':'retry','original':self.current,'applied':applied,
                      'attempts':{'old-topology':['previous-correction']}}
            path.touch()
            journal_writes = []
            def save_journal(target_path, value):
                journal_writes.append(deepcopy(value))
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(layout.access,'read',return_value=record),
                  patch.object(layout,'write_journal',side_effect=save_journal),
                  patch.object(controller,'snapshot',return_value=({},applied,self.modes)),
                  patch.object(controller,'settled',return_value=({},applied,self.modes)),
                  patch.object(controller,'invoke',side_effect=ValueError('KDE not ready'))):
                with self.assertRaisesRegex(ValueError,'KDE not ready'):
                    controller.retry_restore()
                self.assertNotIn('old-topology',record['attempts'])
                self.assertEqual(sum(map(len,record['attempts'].values())),1)
                self.assertTrue(path.exists())
                self.assertTrue(any(value.get('attempts') == {} for value in journal_writes))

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

    def test_snapshot_preserves_exact_refresh_scale_and_advertised_mode_id(self):
        row = {'connected':True,'id':1,'name':'DP-1','currentModeId':'8',
               'modes':[{'id':str(index),'size':{'width':1920,'height':1080},'refreshRate':59.940761}
                        for index in (7,8)],
               'enabled':True,'pos':{'x':-1200,'y':0},'scale':1.234567,'rotation':2,
               'priority':3,'hdr':True,'vrrPolicy':1,'edidHash':'fixture'}
        state,modes = layout.screen_state({'outputs':[row]})
        expected = state['DP-1']
        self.assertTrue(layout.valid_snapshot(state))
        self.assertEqual((expected['mode'][2],expected['modeId'],expected['scale'],expected['priority']),
                         (59.940761,'8',1.234567,3))
        changed = deepcopy(state)
        changed['DP-1']['modeId'] = '7'
        self.assertEqual(layout.changes(changed,state,modes),['output.DP-1.mode.8'])
        self.assertFalse(layout.verified_layout(changed,state,restoring=True))

    def test_current_configuration_never_creates_a_display_transaction(self):
        controller = layout.Layout(None,lambda: 'wayland')
        with (patch.object(controller,'snapshot') as snapshot, patch.object(controller,'invoke') as invoke,
              patch.object(layout,'write_journal') as journal):
            self.assertEqual(controller.apply('current',{}),'')
            snapshot.assert_not_called()
            invoke.assert_not_called()
            journal.assert_not_called()

    def test_persistent_recovery_budget_blocks_duplicate_modesets_across_instances(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'config/journal.json'
            temporary = layout.adaptive_plan(self.current,self.modes,(390,844,3,True,True))
            with (patch.object(Path,'home',return_value=Path(work)),
                  patch.object(layout.access,'ROOT',path.parent)):
                layout.write_journal(path,{'version':3,'session':'fixture','original':self.current,'applied':temporary})
            with (patch.object(layout,'journal_path',return_value=path),
                  patch.object(Path,'home',return_value=Path(work)),
                  patch.object(layout.access,'ROOT',path.parent)):
                for attempt in range(2):
                    controller = layout.Layout(None,lambda: 'wayland')
                    with (patch.object(controller,'snapshot',return_value=({},temporary,self.modes)),
                          patch.object(controller,'settled',return_value=({},temporary,self.modes)),
                          patch.object(controller,'invoke') as invoke):
                        with self.assertRaises(ValueError):
                            controller.restore()
                        self.assertEqual(invoke.call_count,1 if attempt == 0 else 0)
                self.assertTrue(path.exists())

    def test_restoration_requires_later_observations_and_rejects_oscillation(self):
        controller = layout.Layout(None,lambda: 'wayland')
        wrong = deepcopy(self.current)
        wrong['DP-1']['scale'] = 1.5
        with (patch.object(layout.time,'sleep'),
              patch.object(controller,'snapshot',side_effect=[({},row,self.modes) for row in
                  (self.current,self.current,wrong,self.current,wrong,self.current,wrong)])):
            with self.assertRaisesRegex(ValueError,'stable'):
                controller.settled({},self.current,restoring=True)


    def test_exact_restore_delta_preserves_hdr_vrr_rotation_priorities_and_disabled_state(self):
        original = deepcopy(self.current)
        original['DP-1'].update(hdr=True,wcg=True,vrr=1,scale=1.375,rotation='left',position=[-810,0])
        original['HDMI-A-1'].update(enabled=False,priority=0,mirror='')
        temporary = deepcopy(original)
        temporary['DP-1'].update(hdr=False,wcg=False,vrr=0,scale=1,rotation='none',position=[0,0],priority=2)
        temporary['DP-2'].update(priority=1)
        temporary['HDMI-A-1'].update(enabled=True,priority=3)
        delta = layout.restore_fields(temporary,original,temporary)
        recovered,pending = layout.recovery_target(temporary,self.modes,original,delta)
        self.assertEqual(recovered,original)
        self.assertFalse(pending)
        commands = layout.changes(temporary,recovered,self.modes)
        for option in ('DP-1.hdr.enable','DP-1.wcg.enable','DP-1.vrrpolicy.always','DP-1.scale.1.375',
                       'DP-1.position.-810,0','DP-1.rotation.left','DP-1.priority.1','HDMI-A-1.disable'):
            self.assertIn('output.'+option,commands)
