"""Read-only live HTTP pagination check against the disposable volume database."""
import asyncio,os,secrets,subprocess,sys
from pathlib import Path
import asyncpg,httpx

async def main():
    backend=Path(__file__).resolve().parents[2]/'backend'
    url=os.environ['REVIEW_DATABASE_URL'];env=dict(os.environ,DATABASE_URL=url,JWT_SECRET=secrets.token_hex(32),PYTHONPATH=str(backend))
    log=open('/tmp/anifolder-validation-http.log','w')
    process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18036'],cwd=backend,env=env,stdout=log,stderr=subprocess.STDOUT)
    db=await asyncpg.connect(url.replace('postgresql+asyncpg://','postgresql://'))
    requests=0
    try:
        async with httpx.AsyncClient(base_url='http://127.0.0.1:18036',timeout=15) as client:
            for _ in range(100):
                try:
                    if (await client.get('/health/readiness')).status_code==200:break
                except httpx.ConnectError:pass
                await asyncio.sleep(.1)
            else:raise AssertionError('Readiness failed')
            r=await client.get('/api/v1/anime',params={'limit':50});requests+=1
            assert r.status_code==200 and r.json()['total']==6000
            for status in [None,'watching']:
                sql='SELECT anime_id FROM user_anime WHERE user_id=1'+(" AND status='watching'" if status else '')+' ORDER BY updated_at DESC,anime_id DESC'
                expected=[r[0] for r in await db.fetch(sql)];seen=[];page=1
                while True:
                    params={'page':page,'limit':50}
                    if status:params['status']=status
                    r=await client.get('/api/v1/users/volume_user1/list',params=params);requests+=1
                    assert r.status_code==200
                    data=r.json();assert data['total']==len(expected)
                    if not data['items']:break
                    seen.extend(x['id'] for x in data['items']);page+=1
                    assert page<=20
                assert seen==expected and len(seen)==len(set(seen))
                print('PASS live list',status or 'all','rows=',len(seen),'nonempty_pages=',page-1)
            for name,table,column,path in [('activity','user_activity','user_id','/api/v1/users/volume_user1/activity'),('comments','comments','topic_id','/api/v1/topics/1/comments')]:
                expected=[r[0] for r in await db.fetch(f'SELECT id FROM {table} WHERE {column}=1 ORDER BY created_at DESC,id DESC')]
                seen=[];cursor=None;pages=0
                while True:
                    params={'limit':50}
                    if cursor:params['cursor']=cursor
                    r=await client.get(path,params=params);requests+=1;assert r.status_code==200
                    data=r.json();seen.extend(x['id'] for x in data['items']);pages+=1
                    cursor=data['next_cursor']
                    if cursor is None:break
                    assert pages<=20
                assert seen==expected and len(seen)==len(set(seen))
                # Query after the final row using the unchanged public cursor format.
                from app.services.cursor import encode_cursor
                last=await db.fetchrow(f'SELECT created_at,id FROM {table} WHERE {column}=1 ORDER BY created_at,id LIMIT 1')
                r=await client.get(path,params={'limit':50,'cursor':encode_cursor(last[0],last[1])});requests+=1
                assert r.status_code==200 and r.json()=={'items':[],'next_cursor':None}
                print('PASS live',name,'rows=',len(seen),'pages=',pages,'empty_after_last=True')
            print('PASS HTTP requests excluding readiness:',requests)
    finally:
        await db.close();process.terminate();process.wait(timeout=10);log.close()

asyncio.run(main())
