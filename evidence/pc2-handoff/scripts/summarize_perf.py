#!/usr/bin/env python3
import json, glob
for p in sorted(glob.glob('/home/cdxbuild/cdx-evidence/qa259b941-r2/perf.*.json')):
    d = json.load(open(p))
    print('FILE', p)
    print('  capture_status', d.get('capture_status'))
    print('  sample_instants', d.get('sample_instants'), 'rows', d.get('sample_rows'))
    print('  executed_binary_identity', d.get('executed_binary_identity'))
    for key in ('aggregate_canopy','aggregate_shell','incremental_over_plasma_baseline'):
        print(' ', key, json.dumps(d.get(key), sort_keys=True)[:900])
    pp = d.get('per_process', [])
    for row in pp[:6]:
        print('  proc', row.get('role'), row.get('comm'), 'rss', (row.get('rss_kib') or {}).get('mean'), 'pss', (row.get('pss_kib') or {}).get('mean'))
