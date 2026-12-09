"""Private desktop preferences shared by the native window and its UI."""
from pathlib import Path

import bcm_paths
import remote_access as access

# The sidebar and two standard editor fields fit at this logical width.
# The height leaves room for a page heading, controls and a working area.
MIN_WIDTH, MIN_HEIGHT = 860, 600
THEMES = ('system', 'light', 'dark')


def settings(path=None):
    path = path or bcm_paths.config_dir()/'manager-ui.json'
    values = access.read(Path(path), {})
    return {'theme':values.get('theme') if values.get('theme') in THEMES else 'system',
            'startMaximized':values.get('startMaximized') is not False}


def save(values, path=None):
    if values.get('theme') not in THEMES or type(values.get('startMaximized')) is not bool:
        raise ValueError('Choose a supported theme and window preference.')
    path = path or bcm_paths.config_dir()/'manager-ui.json'
    document = {key:values[key] for key in ('theme','startMaximized')}
    access.write(Path(path),document)
    return document


def window_size(width, height):
    minimum = min(MIN_WIDTH,width), min(MIN_HEIGHT,height)
    initial = max(minimum[0], min(1320,width - 80)), max(minimum[1], min(860,height - 80))
    return minimum, initial
