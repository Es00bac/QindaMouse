"""Compare a Portage image with the exact illustration source checkout."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

source,image=map(Path,sys.argv[1:3])
runtime=image/'usr/share/qindamouse'
files=[p for p in (source/'qindamouse').rglob('*')
       if p.is_file() and '__pycache__' not in p.parts]
files.extend(source/name for name in ['venus_protocol.py','holtek_protocol.py',
    'venus_keys.py','venus_qml_models.py','venus_qml_globalmenu.py'])
rows=[]
for path in files:
    relative=path.relative_to(source)
    expected=hashlib.sha256(path.read_bytes()).hexdigest()
    staged=runtime/relative
    actual=hashlib.sha256(staged.read_bytes()).hexdigest() if staged.is_file() else None
    rows.append({'file':str(relative),'sha256':expected,'matches':actual==expected})
required=['usr/bin/qindamouse','usr/bin/qindamouse-cli','usr/bin/qindamouse-service',
    'usr/share/applications/io.github.qindamouse.desktop',
    'usr/lib/systemd/user/qindamouse-service.service',
    'usr/lib/modules-load.d/qindamouse.conf','usr/lib/udev/rules.d/70-qindamouse.rules',
    'usr/lib/udev/rules.d/70-qindamouse-input.rules']
missing=[p for p in required if not (image/p).is_file()]
specs=list((source/'qindamouse/devices').glob('*.json'))
art=[json.loads(p.read_text())['art'] for p in specs]
result={'source_commit':subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip(),
    'image':str(image),'device_specs':len(specs),'selected_model_svgs':len(set(art)),
    'runtime_files':len(rows),'all_runtime_source_files_match':all(r['matches'] for r in rows),
    'missing_required_payload':missing,'required_payload':required,'files':rows}
target=Path(__file__).with_name('package-payload.json')
target.write_text(json.dumps(result,indent=2)+'\n')
print({k:v for k,v in result.items() if k not in ('files','required_payload')})
assert result['all_runtime_source_files_match'] and not missing
assert len(set(art))==len(specs)==127
