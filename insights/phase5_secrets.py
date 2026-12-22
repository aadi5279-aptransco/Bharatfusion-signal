"""Bounded source and validation-report scan. Report filenames only."""
import os
from pathlib import Path
import re
import subprocess

PROJECT=Path(__file__).resolve().parents[1]
JWT=re.compile(rb'(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}')
PRIVATE_KEY=re.compile(rb'-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----')
TEXT={'.py','.js','.jsx','.json','.yml','.yaml','.md','.txt','.bat','.css','.html','.toml','.ini'}


def scan_files(root, reports=(), environ=None):
    env=os.environ if environ is None else environ
    current=[v.encode() for k,v in env.items() if k.startswith('DHAN_') and 'TOKEN' in k and len(v)>=12]
    try:
        listing=subprocess.run(['git','-C',str(root),'ls-files','-z'],capture_output=True,check=True)
        files=[root/os.fsdecode(name) for name in listing.stdout.split(b'\0') if name]
        scope='Tracked working-tree text files'
    except (OSError,subprocess.CalledProcessError):
        files=[p for folder in ('insights','patterns','web/src','tools','tests') for p in (root/folder).rglob('*')]
        files.extend(root.iterdir())
        scope='Installed application source files'
    findings=[]
    checked=0
    for p in [*files,*reports]:
        if not p.is_file() or p.is_symlink():
            continue
        # Installed .env is local configuration. A tracked .env is itself a finding.
        if p.name.startswith('.env') and p.name!='.env.example':
            if scope.startswith('Tracked'):findings.append(str(p.relative_to(root)))
            continue
        if p.suffix.lower() not in TEXT:
            continue
        raw=p.read_bytes()
        checked+=1
        if JWT.search(raw) or PRIVATE_KEY.search(raw) or any(v in raw for v in current):
            findings.append(str(p.relative_to(root)) if p.is_relative_to(root) else p.name)
    return dict(status='FAIL' if findings else 'PASS',scope=scope+' and supplied Phase 5 JSON reports',
                checked=checked,flagged_files=findings,history_and_external_logs_scanned=False)
