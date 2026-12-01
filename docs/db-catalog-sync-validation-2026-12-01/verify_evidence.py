"""Offline audit gate. Preserves the known FAIL instead of declaring all cases PASS."""
import csv,json,re
from pathlib import Path

P=Path(__file__).resolve().parent

def load(name):return json.loads((P/name).read_text())

def main():
    stats=load('import-statistics.json');integrity=load('integrity.json');local=load('local-checks.json');env=load('environment.json');server=load('server-log-review.json')
    full=(P/'pytest-pg16.txt').read_text();col=(P/'test-collection.txt').read_text();related=(P/'catalog-tests-pg16.txt').read_text()
    assert int(re.search(r'(\d+) passed',full)[1])==int(re.search(r'(\d+) tests collected',col)[1])==137
    assert int(re.search(r'(\d+) passed',related)[1])==15
    assert env['postgresql']=='16.16' and env['python'].startswith('3.12.')
    assert stats['exit_code']==0 and not stats['outer_timeout']
    assert stats['anime_count']==integrity['database_anime']==integrity['mapped_fields_matched']==4000
    assert stats['link_count']==integrity['expected_genre_links']==integrity['actual_genre_links']==11032
    assert integrity['seed_translations_verified']==18
    assert all(integrity[k]==0 for k in ['missing_ids','extra_ids','missing_links','extra_links'])
    events=[json.loads(line) for line in (P/'http-trace.jsonl').read_text().splitlines()]
    requests=[r for r in events if r['event']=='request'];responses=[r for r in events if r['event']=='response']
    assert len(requests)==len(responses)==80 and [r['page'] for r in requests]==list(range(1,81))
    assert {r['id'] for r in requests}=={r['id'] for r in responses}
    assert all(r['sort']==['ID'] and r['per_page']==50 for r in requests)
    assert all(r['status']==200 and r['graphql_errors']==0 for r in responses)
    assert len({i for r in responses for i in r['ids']})==4000
    starts=[r['monotonic'] for r in requests]
    min_gap=min(b-a for a,b in zip(starts,starts[1:]));window=max(sum(s<=t<s+60 for t in starts) for s in starts)
    assert min_gap>=2.095 and window==stats['http']['max_requests_in_60_seconds']<=30
    assert stats['cursor_before']==stats['cursor_after']=='100'
    assert all(stats[k]==0 for k in ['max_lock_waiters','max_ungranted_locks','max_blockers','deadlocks_delta','conflicts_delta'])
    assert all(server[k]==0 for k in ['error_lines','long_lock_wait_lines','deadlock_lines','statement_timeout_lines','lock_timeout_lines'])
    samples=list(csv.DictReader((P/'db-monitor.csv').open()));assert len(samples)==stats['monitor_samples']==669
    assert sum(x['status']=='PASS' for x in local)==6
    failures=[x for x in local if x['status']=='FAIL'];assert len(failures)==1 and failures[0]['case']=='late_equal_watermark_updates_across_pages'
    repro=load('cursor-boundary-reproduction.json')
    assert all(r['applied_ids']==[1,2] and r['missed_equal_watermark_id']==3 and r['cursor_after']=='300' for r in repro['results'])
    assert load('privacy-guard-check.json')['status']=='PASS'
    result={'evidence_consistency':'PASS','full_tests_passed':137,'sync_tests_passed':15,'live_import':'PASS','imported_anime':4000,'elapsed_seconds':stats['elapsed_seconds'],'http_status_counts':stats['http']['status_counts'],'observed_rate_limit_respected':True,'exact_source_integrity':'PASS','normal_upsert_and_cursor_cases':'PASS','equal_watermark_late_update_case':'FAIL (controlled, not observed live)','backend_fix':'BLOCKED pending agreement; backend unchanged','observability_limit':'No observed waits/errors; sampling cannot exclude shorter transient waits.'}
    (P/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS evidence audit: 137 tests, 4000 imports; known controlled boundary FAIL retained explicitly')

if __name__=='__main__':main()
