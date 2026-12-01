"""Run exact --full --max-pages 80 CLI against isolated PG/Redis and monitor it.
Use only disposable services; DSNs are supplied externally, never published.
"""
import asyncio,csv,json,os,sys,time
from collections import Counter
from pathlib import Path
import asyncpg
from redis.asyncio import Redis

OUT=Path(__file__).resolve().parent

def validate_raw_directory(raw):
    raw=Path(raw).resolve()
    if raw.is_relative_to(OUT.parents[1].resolve()):
        raise ValueError('Raw API pages must stay outside the repository')
    if raw.exists():
        raise ValueError('Use a fresh raw-page directory; existing payload must not be overwritten')
    return raw

async def main():
    raw=validate_raw_directory(os.environ['SYNC_RAW_PAGES'])
    url=os.environ['REVIEW_DATABASE_URL'];redis_url=os.environ['REVIEW_REDIS_URL']
    db=await asyncpg.connect(url.replace('postgresql+asyncpg://','postgresql://'))
    redis=Redis.from_url(redis_url,decode_responses=True)
    assert await db.fetchval('SELECT count(*) FROM anime')==0,'Import DB must be empty'
    assert await redis.get('catalog:sync:updated_at') is None,'Use a fresh dedicated Redis'
    # Synthetic existing watermark proves that a capped --full pass does not replace it.
    await redis.set('catalog:sync:updated_at',100)
    cursor_before=await redis.get('catalog:sync:updated_at')
    baseline=dict(await db.fetchrow("SELECT deadlocks,conflicts FROM pg_stat_database WHERE datname=current_database()"))
    raw.mkdir()
    instrument=raw.parent/'instrument';instrument.mkdir()
    instrument.joinpath('sitecustomize.py').write_text("import os,runpy\nrunpy.run_path(os.environ['SYNC_OBSERVER_MODULE'])['install']()\n")
    trace=OUT/'http-trace.jsonl';trace.write_text('')
    env=dict(os.environ,DATABASE_URL=url,REDIS_URL=redis_url,DB_ECHO='false',PYTHONPATH=str(instrument)+os.pathsep+str(OUT.parents[1]/'backend'),SYNC_OBSERVER_MODULE=str(OUT/'observe_http.py'),SYNC_HTTP_TRACE=str(trace))
    env.setdefault('SSL_CERT_FILE','/etc/ssl/certs/ca-certificates.crt')
    start=time.monotonic();stop=asyncio.Event();samples=[]
    async def monitor():
        while not stop.is_set():
            row=await db.fetchrow("""SELECT count(*) FILTER(WHERE state='active') AS active,
              count(*) FILTER(WHERE wait_event_type='Lock') AS lock_waiters,
              coalesce(sum(cardinality(pg_blocking_pids(pid))),0)::int AS blockers,
              coalesce(max(extract(epoch FROM clock_timestamp()-query_start)*1000) FILTER(WHERE state='active'),0)::float AS max_query_ms
              FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()""")
            ungranted=await db.fetchval("SELECT count(*) FROM pg_locks WHERE NOT granted AND pid IN(SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid())")
            samples.append({'elapsed_seconds':round(time.monotonic()-start,3),**dict(row),'ungranted':ungranted})
            try:await asyncio.wait_for(stop.wait(),timeout=.25)
            except TimeoutError:pass
    output=(OUT/'import-cli.log').open('w')
    process=await asyncio.create_subprocess_exec(sys.executable,'-m','app.workers.catalog_sync','--full','--max-pages','80',cwd=OUT.parents[1]/'backend',env=env,stdout=output,stderr=asyncio.subprocess.STDOUT)
    task=asyncio.create_task(monitor());timed_out=False
    try:await asyncio.wait_for(process.wait(),timeout=1200)
    except TimeoutError:
        timed_out=True;process.terminate();await process.wait()
    stop.set();await task;output.close()
    elapsed=time.monotonic()-start
    after=dict(await db.fetchrow("SELECT deadlocks,conflicts FROM pg_stat_database WHERE datname=current_database()"))
    stats={'exit_code':process.returncode,'outer_timeout':timed_out,'elapsed_seconds':round(elapsed,3),'anime_count':await db.fetchval('SELECT count(*) FROM anime'),'genre_count':await db.fetchval('SELECT count(*) FROM genres'),'link_count':await db.fetchval('SELECT count(*) FROM anime_genres'),'cursor_before':cursor_before,'cursor_after':await redis.get('catalog:sync:updated_at'),'monitor_samples':len(samples),'max_lock_waiters':max((r['lock_waiters'] for r in samples),default=0),'max_ungranted_locks':max((r['ungranted'] for r in samples),default=0),'max_blockers':max((r['blockers'] for r in samples),default=0),'max_observed_query_ms':max((r['max_query_ms'] for r in samples),default=0),'deadlocks_delta':after['deadlocks']-baseline['deadlocks'],'conflicts_delta':after['conflicts']-baseline['conflicts'],'monitor_interval_seconds':.25,'pg_timeouts':dict(await db.fetchrow("SELECT current_setting('statement_timeout') AS statement_timeout,current_setting('lock_timeout') AS lock_timeout,current_setting('deadlock_timeout') AS deadlock_timeout,current_setting('log_lock_waits') AS log_lock_waits"))}
    with (OUT/'db-monitor.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=list(samples[0]) if samples else ['elapsed_seconds']);writer.writeheader();writer.writerows(samples)
    events=[json.loads(line) for line in trace.read_text().splitlines()]
    requests=[r for r in events if r['event']=='request'];responses=[r for r in events if r['event']=='response'];starts=[r['monotonic'] for r in requests]
    stats['http']={'requests':len(requests),'responses':len(responses),'status_counts':dict(Counter(str(r['status']) for r in responses)),'graphql_errors':sum(r.get('graphql_errors',0) for r in responses),'requests_without_response':len(requests)-len(responses),'min_start_interval_seconds':min((b-a for a,b in zip(starts,starts[1:])),default=None),'max_requests_in_60_seconds':max((sum(t>=s and t<s+60 for t in starts) for s in starts),default=0),'observed_limits':sorted({r['rate_limit'] for r in responses if r.get('rate_limit')}),'media_received':sum(r.get('media_count',0) for r in responses)}
    (OUT/'import-statistics.json').write_text(json.dumps(stats,indent=2)+'\n')
    print(json.dumps(stats,indent=2),flush=True)
    await redis.aclose();await db.close()

if __name__=='__main__':asyncio.run(main())
