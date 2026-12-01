"""Compare deterministic workload fingerprints on two disposable populated DBs.
Both URLs are supplied through REVIEW_DATABASE_URL and REPRO_DATABASE_URL.
Server-managed synced_at/aggregate refresh times are intentionally excluded.
"""
import asyncio,json,os
from pathlib import Path
import asyncpg

TABLES={
'anime':('id,anilist_id,mal_id,title_en,title_ru,kind,status,episodes,aired_on,description','id'),
'users':('id,username,email,password_hash,created_at','id'),
'user_anime':('user_id,anime_id,status,score,episodes_watched,created_at,updated_at','user_id,anime_id'),
'user_activity':('id,user_id,type,anime_id,payload,created_at','id'),
'topics':('id,author_id,anime_id,title,body,comments_count,created_at,last_comment_at','id'),
'comments':('id,topic_id,author_id,parent_id,body,created_at','id'),
}

async def main():
    connections=[]
    try:
        for key in ['REVIEW_DATABASE_URL','REPRO_DATABASE_URL']:
            connections.append(await asyncpg.connect(os.environ[key].replace('postgresql+asyncpg://','postgresql://')))
        result={}
        for table,(columns,order) in TABLES.items():
            query=f"SELECT count(*) AS rows,md5(string_agg(ROW({columns})::text,'|' ORDER BY {order})) AS fingerprint FROM {table}"
            a=dict(await connections[0].fetchrow(query));b=dict(await connections[1].fetchrow(query))
            assert a==b,f'Non-reproducible table: {table}'
            result[table]={'status':'PASS',**a}
        Path(__file__).with_name('reproducibility.json').write_text(json.dumps(result,indent=2)+'\n')
        print('PASS: deterministic fingerprints match for all six workload tables')
    finally:
        for connection in connections:await connection.close()

asyncio.run(main())
