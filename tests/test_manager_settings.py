"""Desktop settings, service pause and packaged manual regressions."""
from contextlib import nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import json
import sys
import tempfile

import build_release
from guide_build import render

sys.path.insert(0,str(build_release.SRC_DIR))
import bcm_paths
import manager_preferences as preferences
import service_maintenance as services


class ManagerSettingsTests(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path,'home',return_value=self.home))

    def test_theme_and_window_preferences_are_independent_and_persistent(self):
        self.assertEqual(preferences.settings(),{'theme':'system','startMaximized':True})
        selected = {'theme':'dark','startMaximized':False}
        preferences.save(selected)
        self.assertEqual(preferences.settings(),selected)
        self.assertFalse((bcm_paths.config_dir()/'remote-settings.json').exists())
        with self.assertRaises(ValueError):
            preferences.save({'theme':'other','startMaximized':False})
        self.assertEqual(preferences.settings(),selected)
        self.assertEqual(preferences.window_size(400,300),((400,300),(400,300)))
        self.assertEqual(preferences.window_size(1920,1080),((860,600),(1320,860)))

    def test_service_pause_preserves_config_and_reactivation_requires_owned_unit(self):
        unit = bcm_paths.REMOTE_UNIT
        after = {'canToggle':True,'active':'inactive','enablement':'disabled'}
        live = {'canToggle':True,'active':'active','enablement':'enabled'}
        import remote_desktop
        import file_transfer
        import release_manager
        with (patch.object(services,'unit_info',side_effect=[live,after,after,live]),
              patch.object(services,'call') as command,
              patch.object(release_manager,'installation_lock',side_effect=nullcontext),
              patch.object(file_transfer,'maintenance_gate',return_value=nullcontext()),
              patch.object(remote_desktop,'stop_and_restore') as recover):
            command.return_value.returncode=0
            services.set_enabled(unit,False,self.home)
            recover.assert_called_once_with()
            self.assertTrue(services.remote_paused(self.home))
            services.set_enabled(unit,True,self.home)
            self.assertFalse(services.remote_paused(self.home))
        with self.assertRaises(ValueError):
            services.set_enabled('NetworkManager.service',False,self.home)

    def test_manual_renders_safe_html_and_points_to_internal_topics(self):
        source = """# Test manual

## Save files

[Remote guide](bcm_remote.md#privacy)
[Unsafe](javascript:alert)
<script>raw</script>

| Feature | Use |
| --- | --- |
| Transfer | Send files safely |

```bash
printf '<input>'
```
"""
        result = render(source,'documentation/desktop.md',
                        {'documentation/desktop.md':'desktop','documentation/bcm_remote.md':'remote'})
        self.assertIn('data-guide="remote" data-anchor="privacy"',result['html'])
        self.assertIn('<thead>',result['html'])
        self.assertIn('&lt;input&gt;',result['html'])
        self.assertNotIn('href="javascript:',result['html'])
        self.assertNotIn('<script>',result['html'])

    def test_pyz_contains_versioned_manual_without_collaboration_docs(self):
        archive = build_release.build_pyz(build_release.current_version(),self.home)
        with ZipFile(archive) as release:
            manual = json.loads(release.read('guides.json'))
        self.assertEqual(manual['version'],build_release.current_version())
        self.assertEqual(len(manual['guides']),len(build_release.RELEASE_DOCS)+2)
        self.assertNotIn('PLAN',manual['guides'])
        self.assertIn('docs-bcm_remote',manual['guides'])
