"""Offline self-review gate for recorded evidence; performs no database writes."""
import json,re,statistics
from pathlib import Path

P=Path(__file__).resolve().parent

def read(name):return (P/name).read_text()

def main():
    env=json.loads(read('environment.json'));plans=json.loads(read('plans-pg16.json'));pages=json.loads(read('pagination.json'))
    passed=int(re.search(r'(\d+) passed',read('pytest-pg16.txt'))[1])
    collected=int(re.search(r'(\d+) tests collected',read('test-collection.txt'))[1])
    assert passed==collected==136
    assert env['postgresql']=='16.16' and env['python'].startswith('3.12.')
    assert env['settings']['enable_seqscan']=='on' and env['settings']['enable_partition_pruning']=='on'
    assert env['counts']=={'anime':6000,'users':500,'user_anime':300000,'user_activity':300000,'topics':200,'comments':60000}
    assert env['ties']=={'user_anime':3,'user_activity':4,'comments':3}
    assert len(plans)==14 and len({(p['group'],str(p['page'])) for p in plans})==14
    assert len(pages)==4 and sum(p['pages'] for p in pages)==33
    assert all(p['status']=='PASS' and p['no_duplicates_or_omissions'] and p['empty_after_last'] for p in pages)
    for plan in plans:
        assert len(plan['execution_ms'])==3 and all(t>=0 for t in plan['execution_ms'])
        assert plan['median_ms']==statistics.median(plan['execution_ms'])
        for scan in plan['scans']:
            if scan['Node Type']=='Seq Scan':
                assert scan['Relation Name']=='anime' or (scan['Relation Name'].endswith('_default') and scan['Actual Rows']==0 and scan.get('Rows Removed by Filter',0)==0)
    pruning={}
    for group,excluded_count in [('activity',3),('comments',1)]:
        first=next(p for p in plans if p['group']==group and p['page']==1)
        n=next(p['pages'] for p in pages if p['group']==group)
        last=next(p for p in plans if p['group']==group and p['page']==n)
        before={s['Relation Name'] for s in first['scans']};after={s['Relation Name'] for s in last['scans']}
        assert after<=before and len(before-after)==excluded_count
        pruning[group]={'status':'PASS','first_relations':sorted(before),'last_relations':sorted(after),'excluded':sorted(before-after)}
    assert 'Все проверки схемы пройдены' in read('schema-checks-pg16.txt')
    assert 'PASS: migration head' in read('schema-inventory-pg16.txt')
    assert 'PASS: 0002 author deletion preserves review' in read('migration-behavior-pg16.txt')
    assert 'PASS HTTP requests excluding readiness: 38' in read('http-smoke-pg16.txt')
    assert 'Expected untouched identity sequences' in read('identity-guard-check.txt')
    reproducibility=json.loads(read('reproducibility.json'));assert len(reproducibility)==6 and all(x['status']=='PASS' for x in reproducibility.values())
    result={'status':'PASS','tests':{'passed':passed,'collected':collected,'reference_in_task':137,'reference_difference':passed-137},'workload':env['counts'],'pagination':{'nonempty_pages':33,'empty_probes':4,'status':'PASS'},'pruning':pruning,'schema':'PASS','http_requests':38,'identity_guard':'PASS (expected rejection)','deterministic_reproduction':'PASS','catalog_sync':'BLOCKED (API compatibility fix not in tested main)'}
    (P/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS offline evidence checks; 136 checked-in tests, 33 pages, 14 plan cases, pruning verified, reference difference -1 recorded')

if __name__=='__main__':main()
