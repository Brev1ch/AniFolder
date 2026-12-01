"""Validate actual main services on the fixed volume dataset; only reads the DB.
Run from backend with PYTHONPATH=. and REVIEW_DATABASE_URL supplied externally.
"""
import asyncio,json,math,os,platform,statistics,subprocess
from pathlib import Path
import asyncpg
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession,create_async_engine
from app.models.enums import ListStatus
from app.services import library_service,community_service
from app.services.cursor import encode_cursor

OUT=Path(__file__).resolve().parent
URL=os.environ['REVIEW_DATABASE_URL']

def nodes(n):
    yield n
    for child in n.get('Plans',[]):yield from nodes(child)

async def main():
    db=await asyncpg.connect(URL.replace('postgresql+asyncpg://','postgresql://'))
    engine=create_async_engine(URL)
    captured=[]
    @event.listens_for(engine.sync_engine,'before_cursor_execute')
    def capture(conn,cursor,sql,params,context,executemany):
        if sql.lstrip().startswith('SELECT'):captured.append((sql,tuple(params)))
    records=[]; transcript=[]; pagination=[]
    async def explain(group,label,statements):
        for sql,params in statements:
            target=(group.startswith('list') and sql.startswith('SELECT user_anime.')) or (group=='activity' and 'FROM user_activity ' in sql) or (group=='comments' and 'FROM comments ' in sql)
            if not target:continue
            plans=[json.loads(await db.fetchval('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+sql,*params))[0] for _ in range(3)]
            textplan='\n'.join(row[0] for row in await db.fetch('EXPLAIN (ANALYZE, BUFFERS) '+sql,*params))
            plan=plans[0]
            scans=[{k:n[k] for k in ['Node Type','Relation Name','Index Name','Index Cond','Filter','Actual Rows','Actual Loops','Rows Removed by Filter','Rows Removed by Index Recheck','Shared Hit Blocks','Shared Read Blocks'] if k in n} for n in nodes(plan['Plan']) if 'Scan' in n['Node Type']]
            records.append({'group':group,'page':label,'sql':sql,'parameters':params,'service_sql_count':len(statements),'execution_ms':[p['Execution Time'] for p in plans],'median_ms':statistics.median(p['Execution Time'] for p in plans),'plan':plan,'scans':scans})
            transcript.extend(['\n=== '+group+' / '+str(label)+' ===',sql,'Parameters: '+repr(params),textplan])
    async with AsyncSession(engine,expire_on_commit=False) as session:
        for group,status in [('list/all',None),('list/watching',ListStatus.WATCHING)]:
            query='SELECT anime_id FROM user_anime WHERE user_id=1'
            if status:query+=" AND status='watching'"
            expected=await db.fetch(query+' ORDER BY updated_at DESC,anime_id DESC')
            ids=[r['anime_id'] for r in expected]; seen=[]; pages=math.ceil(len(ids)/50)
            samples={1,max(1,(pages+1)//2),pages}
            for page in range(1,pages+1):
                captured.clear()
                result=await library_service.get_user_list(session,'volume_user1',status,page,50)
                actual=[r.id for r in result.items]
                assert result.total==len(ids) and actual==ids[(page-1)*50:page*50]
                seen.extend(actual)
                if page in samples:await explain(group,page,list(captured))
            result=await library_service.get_user_list(session,'volume_user1',status,pages+1,50)
            assert not result.items and result.total==len(ids)
            assert seen==ids and len(set(seen))==len(ids)
            pagination.append({'group':group,'status':'PASS','rows':len(ids),'pages':pages,'page_size':50,'first_middle_last':sorted(samples),'no_duplicates_or_omissions':True,'empty_after_last':True})
        for group,table,column,owner in [('activity','user_activity','user_id',1),('comments','comments','topic_id',1)]:
            expected=await db.fetch(f'SELECT id,created_at FROM {table} WHERE {column}=$1 ORDER BY created_at DESC,id DESC',owner)
            ids=[r['id'] for r in expected];seen=[];pages=math.ceil(len(ids)/50);samples={1,max(1,(pages+1)//2),pages};cursor=None
            for page in range(1,pages+1):
                captured.clear()
                result=await library_service.get_activity(session,'volume_user1',cursor,50) if group=='activity' else await community_service.list_comments(session,owner,cursor,50)
                actual=[r.id for r in result.items]
                assert actual==ids[(page-1)*50:page*50]
                seen.extend(actual)
                if page<pages:assert result.next_cursor is not None
                else:assert result.next_cursor is None
                cursor=result.next_cursor
                if page in samples:await explain(group,page,list(captured))
            captured.clear()
            exhausted=encode_cursor(expected[-1]['created_at'],ids[-1])
            result=await library_service.get_activity(session,'volume_user1',exhausted,50) if group=='activity' else await community_service.list_comments(session,owner,exhausted,50)
            assert not result.items and result.next_cursor is None
            await explain(group,'exhausted',list(captured))
            assert seen==ids and len(set(seen))==len(ids)
            pagination.append({'group':group,'status':'PASS','rows':len(ids),'pages':pages,'page_size':50,'first_middle_last':sorted(samples),'no_duplicates_or_omissions':True,'empty_after_last':True})
    env={'postgresql':await db.fetchval('SHOW server_version'),'python':platform.python_version(),'base_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'settings':dict(await db.fetchrow("SELECT current_setting('enable_seqscan') AS enable_seqscan,current_setting('enable_partition_pruning') AS enable_partition_pruning,current_setting('random_page_cost') AS random_page_cost,current_setting('work_mem') AS work_mem,current_setting('TimeZone') AS timezone")),'counts':{t:await db.fetchval('SELECT count(*) FROM '+t) for t in ['anime','users','user_anime','user_activity','topics','comments']},'partitions':[dict(r) for r in await db.fetch("SELECT tableoid::regclass::text AS relation,count(*) AS rows FROM user_activity GROUP BY 1 UNION ALL SELECT tableoid::regclass::text,count(*) FROM comments GROUP BY 1 ORDER BY 1")],'ties':{t:await db.fetchval(f'SELECT max(n) FROM (SELECT count(*) n FROM {t} WHERE '+('user_id=1' if t!='comments' else 'topic_id=1')+f' GROUP BY '+('updated_at' if t=='user_anime' else 'created_at')+') x') for t in ['user_anime','user_activity','comments']}}
    (OUT/'plans-pg16.json').write_text(json.dumps(records,indent=2,default=str)+'\n')
    (OUT/'plans-pg16.txt').write_text('\n'.join(transcript)+'\n')
    (OUT/'pagination.json').write_text(json.dumps(pagination,indent=2)+'\n')
    (OUT/'environment.json').write_text(json.dumps(env,indent=2)+'\n')
    summary=[]
    for r in records:
        summary.append(f"{r['group']} page={r['page']} median_ms={r['median_ms']} SQL_count={r['service_sql_count']}")
        for scan in r['scans']:summary.append('  '+json.dumps(scan,ensure_ascii=False))
    (OUT/'plan-summary.txt').write_text('\n'.join(summary)+'\n')
    print(json.dumps(pagination,indent=2))
    print('\n'.join(summary))
    await engine.dispose();await db.close()

asyncio.run(main())
