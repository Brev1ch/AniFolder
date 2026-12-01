"""Observational HTTPX hooks for the unchanged catalog_sync CLI.
Only page/sort/status/timing/rate-limit fields are published. Raw pages stay in /tmp.
No request frequency/retry/body/headers are changed.
"""
import json,os,time
from datetime import datetime,timezone
from pathlib import Path
import httpx

_seq=0

def emit(item):
    with Path(os.environ['SYNC_HTTP_TRACE']).open('a') as f:f.write(json.dumps(item)+'\n')

async def request_hook(request):
    global _seq
    if request.url.host!='graphql.anilist.co':return
    _seq+=1
    request.extensions['_validation_id']=_seq
    request.extensions['_validation_time']=time.monotonic()
    variables=json.loads(request.content)['variables']
    emit({'event':'request','id':_seq,'monotonic':time.monotonic(),'utc':datetime.now(timezone.utc).isoformat(),'page':variables['page'],'sort':variables['sort'],'per_page':variables['perPage']})

async def response_hook(response):
    request=response.request
    if '_validation_id' not in request.extensions:return
    await response.aread()
    record={'event':'response','id':request.extensions['_validation_id'],'status':response.status_code,'duration_seconds':time.monotonic()-request.extensions['_validation_time'],'rate_limit':response.headers.get('x-ratelimit-limit'),'rate_remaining':response.headers.get('x-ratelimit-remaining'),'rate_reset':response.headers.get('x-ratelimit-reset'),'retry_after':response.headers.get('retry-after')}
    try:
        payload=response.json();page=(payload.get('data') or {}).get('Page') or {};media=page.get('media') or []
        record.update({'media_count':len(media),'graphql_errors':len(payload.get('errors') or []),'ids':[m['id'] for m in media],'has_next':(page.get('pageInfo') or {}).get('hasNextPage')})
        if media:
            variables=json.loads(request.content)['variables']
            Path(os.environ['SYNC_RAW_PAGES']).joinpath(f"page-{variables['page']:03d}.json").write_text(json.dumps(payload))
    except (ValueError,TypeError,KeyError):record['body_format']='non-GraphQL-JSON'
    emit(record)

def install():
    original=httpx.AsyncClient.__init__
    def init(self,*args,**kwargs):
        hooks=kwargs.setdefault('event_hooks',{})
        hooks['request']=list(hooks.get('request',[]))+[request_hook]
        hooks['response']=list(hooks.get('response',[]))+[response_hook]
        return original(self,*args,**kwargs)
    httpx.AsyncClient.__init__=init
