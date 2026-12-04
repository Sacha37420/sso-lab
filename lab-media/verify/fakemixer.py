"""Faux mixeur de verify.sh (contrat haut-parleur v2) : pose dans /fakemixer (volume lmt-fakemixer,
lu par verify/fakeamixer.sh dans la capture de test) le contenu que rend `amixer -c LmtSonde
contents`, d'après le relevé RÉEL de la carte PCH (verify/pch.contents.txt, 2026-11-26).

usage : fakemixer.py <scénario>
"""
import os
import sys

DIR = '/fakemixer'
CARD = 'LmtSonde'
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pch.contents.txt')
PLUGGED = {'Line Out Jack': 'on', 'Front Headphone Jack': 'off'}
SCENARIOS = {
    'audible':    PLUGGED,
    'unplugged':  {**PLUGGED, 'Line Out Jack': 'off'},
    'low':        {**PLUGGED, 'Master Playback Volume': '10'},            # 10/87 = 11 % < 20
    'muted':      {**PLUGGED, 'Line Out Playback Switch': 'on,off'},
    'automute':   {**PLUGGED, 'Front Headphone Jack': 'on'},              # Auto-Mute Mode = Line Out+Speaker
    'disabled':   {**PLUGGED, 'Front Headphone Jack': 'on', 'Auto-Mute Mode': '0'},
    'unreadable': {**PLUGGED, 'Line Out Playback Volume': None, 'Line Out Playback Switch': None},
    'fail':       PLUGGED,                                                 # amixer lui-même en échec
    'real':       {},                                                      # le relevé tel quel
}


def render(changes):
    out, skip, cur = [], False, None
    with open(BASE) as fh:
        lines = fh.read().splitlines()
    for line in lines:
        if line.startswith('numid='):
            cur = None if (',index=' in line or ',device=' in line) else line.split("name='", 1)[1].split("'", 1)[0]
            skip = cur is not None and cur in changes and changes[cur] is None
        if skip:
            continue
        if line.startswith('  : values=') and cur in changes:
            line = '  : values=' + changes[cur]
        out.append(line)
    return '\n'.join(out) + '\n'


def main(name):
    os.makedirs(DIR, exist_ok=True)
    tmp = os.path.join(DIR, f'.{CARD}.tmp')
    with open(tmp, 'w') as fh:
        fh.write(render(SCENARIOS[name]))
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(DIR, CARD))
    fail = os.path.join(DIR, f'{CARD}.fail')
    if name == 'fail':
        open(fail, 'w').close()
    elif os.path.exists(fail):
        os.remove(fail)


if __name__ == '__main__':
    main(sys.argv[1])
