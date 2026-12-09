"""Install this ZIP's Insights code with backups; preserve credentials and data."""
import argparse
import shutil
from datetime import datetime
from pathlib import Path


def install(source, target):
    source=Path(source).resolve();target=Path(target).resolve()
    if source==target:raise ValueError('Extract the update separately from the installed application')
    if not (target/'insights'/'service.py').is_file() or not (target/'web'/'package.json').is_file():
        raise ValueError('Destination is not the existing BharatSignal Fusion Insights project')
    required=['insights/fii_holdings.py','insights/fii_stock_deals.py','insights/service.py',
              'insights/api.py','insights/strategies/btst_closing.py',
              'web/src/main.js','web/src/styles.css']
    for relative in required:
        if not (source/relative).is_file():raise ValueError('Update archive missing '+relative)
    # Copy the complete Python module set, so partial older installs gain all
    # dependencies. Unrelated local-only files are retained.
    files=sorted((source/'insights').rglob('*.py'))
    if (source/'patterns').is_dir():
        files+=sorted(p for p in (source/'patterns').rglob('*') if p.suffix in ('.py','.json','.md'))
    files.append(source/'tools'/'install_fii_holdings_update.py')
    files.append(source/'run_insights.py')
    for name in ('UPDATE_PHASE5.bat','PHASE5_CHECK.bat','PHASE5_VALIDATION.md','requirements-phase5.txt','tests/browser_runtime.py','tests/browser_price_review.py','tests/browser_phase4_tabs.py','tests/browser_ai_dashboard.py','UPDATE_AI_DASHBOARD.bat','insights/ai_dashboard/LICENSE.txt','UPDATE_PHASE4.bat','PHASE4_CHECK.bat','PHASE4_TABS.md','tools/benchmark_phase4_scanner.py','PHASE0_CHECK.bat','PHASE0_DATA_CONTRACT.md','PHASE2_CHECK.bat','PHASE2_PATTERNS.md','PHASE3_CHECK.bat','PHASE3_MODEL_LAB.md','requirements-phase3.txt','PHASE3_RESEARCH.md','PHASE3B_DATASETS.md','PHASE3D_REPAIR.md','PHASE3D_SESSION_FIX.md','PHASE3E_WORKBENCH.md'):
        if (source/name).is_file():files.append(source/name)
    scheduler_test=source/'tests'/'test_staged_scheduler.py'
    if scheduler_test.is_file():files.append(scheduler_test)
    files+=sorted(p for p in (source/'web'/'src').rglob('*') if p.suffix in ('.js','.jsx','.css'))
    # A locally customized manifest keeps its own dependency resolution.
    lockfile=source/'web'/'package-lock.json'
    if lockfile.is_file():
        bundled_manifest=(source/'web'/'package.json').read_bytes().splitlines()
        installed_manifest=(target/'web'/'package.json').read_bytes().splitlines()
        if bundled_manifest==installed_manifest:
            files.append(lockfile)
    plan = []
    for src in files:
        relative = src.relative_to(source)
        dest = target / relative
        if not dest.is_file() or src.read_bytes() != dest.read_bytes():
            plan.append((src, relative, dest))
    if not plan:
        print('The installed source files are already up to date.')
        return None
    backup=target/'update_backups'/('fii-holdings-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(parents=True,exist_ok=False)
    for _,relative,dest in plan:
        if dest.exists():
            saved=backup/relative;saved.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(dest,saved)
    written=[]
    try:
        for src,relative,dest in plan:
            existed=dest.exists();dest.parent.mkdir(parents=True,exist_ok=True)
            written.append((relative,dest,existed));shutil.copy2(src,dest)
    except Exception:
        for relative,dest,existed in reversed(written):
            if existed:shutil.copy2(backup/relative,dest)
            elif dest.exists():dest.unlink()
        raise
    print('Installed',len(plan),'source files. Backup:',backup)
    print('Credentials, settings and databases were not changed. Run tests and rebuild the frontend.')
    return backup


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--project',required=True)
    args=parser.parse_args()
    try:install(Path(__file__).resolve().parents[1],args.project)
    except (OSError,ValueError) as exc:raise SystemExit('UPDATE STOPPED: '+str(exc))

