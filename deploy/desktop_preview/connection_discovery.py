"""Bounded, read-only address hints. SSH config is parsed, never executed."""
from pathlib import Path
import shlex
import re


def ssh_profiles(home=None):
    file=Path(home or Path.home())/'.ssh/config'
    try:
        if file.stat().st_size > 256*1024: return []
        lines=file.read_text().splitlines()
    except (OSError,UnicodeError): return []
    blocks=[];current=None
    for line in lines:
        try: parts=shlex.split(line,comments=True)
        except ValueError: continue
        if not parts: continue
        key=parts[0].lower()
        if key=='host':
            current={'aliases':parts[1:]};blocks.append(current)
        elif key=='match': current=None
        elif current is not None and len(parts)>1:
            current.setdefault(key,' '.join(parts[1:]))
    result=[]
    for block in blocks[:64]:
        aliases=block['aliases']
        if not aliases or any(re.search(r'[*?!%]',a) for a in aliases):continue
        if any(k in block for k in ('proxycommand','proxyjump','include','localcommand')):continue
        host=block.get('hostname',aliases[0]);user=block.get('user','')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,251}',host):continue
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}',user):continue
        try: port=int(block.get('port','22'))
        except ValueError:continue
        if not 1<=port<=65535:continue
        key=block.get('identityfile','')
        if key.startswith('~/'):key=str(Path(home or Path.home())/key[2:])
        if key and (not Path(key).is_absolute() or '%' in key):continue
        result.append({'name':aliases[0], 'method':'ssh','device':'other','wording':'simple',
                       'ssh_host':host,'ssh_user':user,'ssh_port':port,'ssh_key':key,'api_port':8790})
    return result[:24]
