"""Network/DB/Redis-free reproduction of the equal-watermark paging edge case.
Requires project dependencies and PYTHONPATH=backend. Does not change backend.
"""
import asyncio,json
from pathlib import Path
from unittest.mock import patch
from app.workers import catalog_sync as worker

async def main():
    state={'cursor':'100','applied':[],'calls':[]}
    class Redis:
        @staticmethod
        def from_url(*a,**k):return Redis()
        async def ping(self):pass
        async def get(self,key):return state['cursor']
        async def set(self,key,value):state['cursor']=str(value)
        async def close(self,**kwargs):pass
    class Session:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
    class Client:
        async def fetch_page(self,page,sort):
            state['calls'].append(page)
            media=[{'id':1,'updatedAt':300},{'id':2,'updatedAt':100}] if page==1 else [{'id':3,'updatedAt':100}]
            return {'data':{'Page':{'media':media,'pageInfo':{'hasNextPage':page==1}}}}
        async def close(self):pass
    async def apply(session,medias):state['applied'].extend(m['id'] for m in medias);return len(medias)
    results=[]
    with patch.object(worker,'Redis',Redis),patch.object(worker,'SessionLocal',Session),patch.object(worker,'AniListClient',Client),patch.object(worker,'apply_media_batch',apply):
        for attempt in [1,2]:
            state['calls']=[];state['applied']=[]
            await worker.run()
            assert state['calls']==[1] and state['applied']==[1,2] and state['cursor']=='300'
            results.append({'run':attempt,'requested_pages':list(state['calls']),'applied_ids':list(state['applied']),'missed_equal_watermark_id':3,'cursor_after':state['cursor']})
    result={'scenario':'A change made after the prior snapshot, in the same one-second updatedAt bucket as its cursor, spans pages','status':'FAIL (controlled edge case; not observed in live import)','results':results,'recommendation':'Discuss consuming all rows equal to the old watermark (stop at strictly older time), overlap and stable tie ordering; add multi-page equal-timestamp and concurrent-change regressions.'}
    Path(__file__).with_name('cursor-boundary-reproduction.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

asyncio.run(main())
