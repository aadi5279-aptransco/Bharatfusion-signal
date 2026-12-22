"""Run offline checks away from broker credentials and installed user databases."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT=Path(__file__).resolve().parents[1]
GROUPS={'insights':'insights/tests','patterns':'patterns/tests','core':'tests'}
UI=('browser_phase5_states','browser_phase4_tabs','browser_ai_dashboard','browser_gap_layers','browser_triple_ema','browser_option_retest','browser_chart_signals','browser_price_review','browser_smart_money')


def run_child(group):
    tests=unittest.defaultTestLoader.discover(str(PROJECT/GROUPS[group]))
    results=unittest.TextTestRunner(stream=io.StringIO(),verbosity=0).run(tests)
    required_skips=[str(t) for t,_ in results.skipped if 'phase5' in str(t) or 'alpha_lab' in str(t)]
    state='FAIL' if not results.wasSuccessful() or not results.testsRun else 'BLOCKED' if required_skips else 'PASS'
    print('PHASE5_RESULT '+json.dumps(dict(status=state,required_skips=required_skips,
        tests=results.testsRun,skipped=[str(t) for t,_ in results.skipped],
        failures=[str(t) for t,_ in results.errors+results.failures],
        unexpected_successes=[str(t) for t in results.unexpectedSuccesses])))


def run_offline(ui=False):
    groups={}
    for name in UI if ui else GROUPS:
        with TemporaryDirectory() as folder:
            env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DHAN_','BHARATSIGNAL_','INSIGHTS_'))}
            env.update(BHARATSIGNAL_INSIGHTS_HOME=folder, ENABLE_ORDER_PLACEMENT='false',
                       PYTHON_DOTENV_DISABLED='1')
            args=[sys.executable,str(PROJECT/'tests'/(name+'.py'))] if ui else [sys.executable,'-m','insights.phase5_suite',name]
            try:
                proc=subprocess.run(args,cwd=PROJECT,env=env,capture_output=True,text=True,errors='replace',timeout=600)
                if ui:
                    groups[name]=dict(status='PASS' if not proc.returncode else 'FAIL',exit_code=proc.returncode)
                else:
                    records=[s.split(' ',1)[1] for s in proc.stdout.splitlines() if s.startswith('PHASE5_RESULT ')]
                    groups[name]=json.loads(records[-1]) if records and not proc.returncode else dict(status='FAIL',reason='Test runner failed')
            except (OSError,subprocess.TimeoutExpired,ValueError):
                groups[name]=dict(status='FAIL',reason='Test runner unavailable, timed out, or returned an invalid result')
    states=[g['status'] for g in groups.values()]
    return dict(status='FAIL' if 'FAIL' in states else 'BLOCKED' if 'BLOCKED' in states else 'PASS',
                environment='Local test fixtures',groups=groups)


if __name__=='__main__':
    run_child(sys.argv[1])
