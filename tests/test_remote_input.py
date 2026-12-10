"""Remote Input event schema and fixed ydotool invocation tests."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sources'))
import remote_input


class RemoteInputTests(unittest.TestCase):
    def test_event_schema_maps_only_bounded_pointer_scroll_mouse_and_keys(self):
        self.assertEqual(remote_input.event_arguments({'type':'move','dx':-12,'dy':24}),
                         ['mousemove','-x','-12','-y','24'])
        self.assertEqual(remote_input.event_arguments({'type':'scroll','delta':2}),
                         ['mousemove','--wheel','-x','0','-y','2'])
        self.assertEqual(remote_input.event_arguments({'type':'click','button':'right'}),
                         ['click','0xC1'])
        self.assertEqual(remote_input.event_arguments({'type':'key','keys':['LEFTCTRL','C']}),
                         ['key','29:1','46:1','46:0','29:0'])
        self.assertEqual(remote_input.event_arguments(
            {'type':'key','keys':['LEFTCTRL','LEFTALT','LEFTSHIFT','LEFTMETA','F12']}),
            ['key','29:1','56:1','42:1','125:1','88:1','88:0','125:0','42:0','56:0','29:0'])
        self.assertIsNone(remote_input.event_arguments({'type':'keepalive'}))

    def test_invalid_or_unbounded_events_are_rejected(self):
        for event in (
            {'type':'move','dx':181,'dy':0},
            {'type':'move','dx':True,'dy':0},
            {'type':'move','dx':0,'dy':0},
            {'type':'scroll','delta':6},
            {'type':'click','button':'forward'},
            {'type':'key','keys':['LEFTCTRL','NOT_A_KEY']},
            {'type':'key','keys':['C','C']},
            {'type':'key','keys':['C'],'command':'id'},
            ['move',1,2],
        ):
            with self.subTest(event=event),self.assertRaises(ValueError):
                remote_input.event_arguments(event)

    def test_session_never_interprets_client_data_as_a_command(self):
        source=(json.dumps({'type':'key','keys':['LEFTCTRL','C']})+'\n'+
                json.dumps({'type':'move','dx':999999,'dy':0})+'\n').encode()
        output=StringIO()
        result=SimpleNamespace(returncode=0)
        with (patch.object(remote_input,'socket_available',return_value=True),
              patch.object(remote_input.shutil,'which',return_value='/usr/bin/ydotool'),
              patch.object(remote_input.sys,'stdin',SimpleNamespace(buffer=BytesIO(source))),
              patch.object(remote_input.subprocess,'run',return_value=result) as invoke,
              redirect_stdout(output)):
            self.assertEqual(remote_input._run_session(),0)
        self.assertEqual(output.getvalue().splitlines(),['{"ready":true}','{"ok":true}','{"ok":false}'])
        invoke.assert_called_once()
        args=invoke.call_args.args[0]
        self.assertEqual(args,['/usr/bin/ydotool','key','29:1','46:1','46:0','29:0'])
        self.assertNotIn('shell',invoke.call_args.kwargs)

    def test_install_status_requires_regular_owned_helper_and_live_socket(self):
        directory=Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree,directory)
        self.assertFalse(remote_input.available(directory))
        helper=directory/'remote-input'
        helper.write_text('helper',encoding='utf-8')
        with patch.object(remote_input,'socket_available',return_value=True):
            self.assertTrue(remote_input.available(directory))
            link=directory/'linked'
            link.symlink_to(helper)
            helper.unlink()
            link.rename(helper)
            self.assertFalse(remote_input.available(directory))

    def test_device_keyboard_sends_committed_utf8_through_stdin(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        helper = home/'.local/share/bazzite-companion-manager/bin/clipboard-ssh'
        helper.parent.mkdir(parents=True)
        helper.touch()
        event = {'type':'text','erase':2,'text':'Caffè 🍵'}
        source = (json.dumps(event,ensure_ascii=False)+'\n').encode()
        with (patch.object(Path,'home',return_value=home),
              patch.object(remote_input,'socket_available',return_value=True),
              patch.object(remote_input.shutil,'which',return_value='/usr/bin/ydotool'),
              patch.object(remote_input.sys,'stdin',SimpleNamespace(buffer=BytesIO(source))),
              patch.object(remote_input.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as invoke,
              redirect_stdout(StringIO())):
            self.assertEqual(remote_input._run_session(),0)
        self.assertEqual(invoke.call_args.args[0],[str(helper),'--live-edits'])
        self.assertEqual(json.loads(invoke.call_args.kwargs['input']),[{'erase':2,'text':'Caffè 🍵'}])


if __name__=='__main__':
    unittest.main()
