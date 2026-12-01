"""Local-only checks on imported AniList data. No network calls; outer rollback.
Run after import has finished. REVIEW_DATABASE_URL / REVIEW_REDIS_URL are external.
"""
import asyncio,copy,json,os
from pathlib import Path
from unittest.mock import patch
import asyncpg
from redis.asyncio import Redis
from sqlalchemy import select,text
from sqlalchemy.ext.asyncio import AsyncSession,create_async_engine
from app.models.anime import Anime,Genre,anime_genres
from app.workers import catalog_sync as worker

OUT=Path(__file__).resolve().parent

async def names(session,aid):
    return sorted((await session.scalars(select(Genre.name_en).join(anime_genres,Genre.id==anime_genres.c.genre_id).where(anime_genres.c.anime_id==aid))).all())

async def main():
    raw=Path(os.environ['SYNC_RAW_PAGES'])
    media=json.loads(next(raw.glob('page-001.json')).read_text())['data']['Page']['media']
    media=[m for m in media if worker.map_media(m) is not None]
    assert len(media)>=3
    engine=create_async_engine(os.environ['REVIEW_DATABASE_URL'])
    redis=Redis.from_url(os.environ['REVIEW_REDIS_URL'],decode_responses=True)
    results=[]
    async with engine.connect() as conn:
        outer=await conn.begin()
        try:
            async with AsyncSession(bind=conn,expire_on_commit=False,join_transaction_mode='create_savepoint') as session:
                before_count=await session.scalar(text('SELECT count(*) FROM anime'))
                before_ids=dict((await session.execute(select(Anime.anilist_id,Anime.id).where(Anime.anilist_id.in_([m['id'] for m in media])))).all())
                target=next(m for m in media if m.get('genres'))
                aid=before_ids[target['id']]
                await session.execute(text('UPDATE anime SET title_ru=:ru WHERE id=:aid'),{'ru':'Контрольный локальный перевод','aid':aid})
                genre=await session.scalar(select(Genre).where(Genre.name_en==target['genres'][0]))
                genre.name_ru='Контрольный перевод жанра';await session.flush()
                for _ in range(2):await worker.apply_media_batch(session,copy.deepcopy(media))
                after_ids=dict((await session.execute(select(Anime.anilist_id,Anime.id).where(Anime.anilist_id.in_(before_ids)))).all())
                assert after_ids==before_ids and await session.scalar(text('SELECT count(*) FROM anime'))==before_count
                assert await session.scalar(select(Anime.title_ru).where(Anime.id==aid))=='Контрольный локальный перевод'
                await session.refresh(genre);assert genre.name_ru=='Контрольный перевод жанра'
                for m in media:assert await names(session,before_ids[m['id']])==sorted(set(m.get('genres') or []))
                results.append({'case':'repeat_real_page_twice','status':'PASS','rows':len(media),'stable_internal_ids':True,'stable_anime_count':before_count,'translations_preserved':True,'genre_snapshots_match':True})
                other=next(m for m in media if m['id']!=target['id']);other_names=await names(session,before_ids[other['id']])
                changed=copy.deepcopy(target);changed['genres']=[];changed['idMal']=None
                await worker.apply_media_batch(session,[changed])
                assert await names(session,aid)==[] and await session.scalar(select(Anime.mal_id).where(Anime.id==aid)) is None
                changed['genres']=['Drama']
                await worker.apply_media_batch(session,[changed])
                assert await names(session,aid)==['Drama'] and await names(session,before_ids[other['id']])==other_names
                results.append({'case':'replace_empty_then_nonempty_genres_and_clear_mal_id','status':'PASS','other_title_unchanged':True})
        finally:await outer.rollback()
    initial=await redis.get(worker.CURSOR_KEY)
    async def cursor_case(name,pages,expect_calls,expect_cursor,error=None,max_pages=None,full=False):
        await redis.set(worker.CURSOR_KEY,100);calls=[]
        class Client:
            async def fetch_page(self,page,sort):
                calls.append({'page':page,'sort':sort});value=pages[page]
                if isinstance(value,Exception):raise value
                return value
            async def close(self):pass
        async with engine.connect() as conn:
            tx=await conn.begin()
            try:
                factory=lambda:AsyncSession(bind=conn,expire_on_commit=False,join_transaction_mode='create_savepoint')
                with patch.object(worker,'AniListClient',Client),patch.object(worker,'SessionLocal',factory):
                    if error:
                        try:await worker.run(full=full,max_pages=max_pages)
                        except error:pass
                        else:raise AssertionError('Expected controlled failure')
                    else:await worker.run(full=full,max_pages=max_pages)
                saved=await redis.get(worker.CURSOR_KEY)
                assert [c['page'] for c in calls]==expect_calls and saved==str(expect_cursor)
                results.append({'case':name,'status':'PASS','calls':calls,'cursor_after':saved})
            finally:await tx.rollback()
    def payload(m,updated,has_next=True):
        m=copy.deepcopy(m);m['updatedAt']=updated
        return {'data':{'Page':{'media':[m],'pageInfo':{'hasNextPage':has_next}}}}
    try:
        await cursor_case('incremental_boundary_stops_at_old_page',{1:payload(media[0],300),2:payload(media[1],100),3:payload(media[2],50)},[1,2],300)
        bad=copy.deepcopy(media[1]);bad['startDate']={'year':2024,'month':2,'day':31}
        await cursor_case('failed_second_page_preserves_cursor',{1:payload(media[0],300),2:payload(bad,200)},[1,2],100,error=ValueError)
        await cursor_case('max_pages_preserves_cursor',{1:payload(media[0],300),2:payload(media[1],200)},[1],100,max_pages=1,full=True)
        await cursor_case('failed_fetch_preserves_cursor',{1:payload(media[0],300),2:RuntimeError('Controlled fetch failure')},[1,2],100,error=RuntimeError)
        # Investigative edge case: late changes at the old one-second watermark
        # straddle pages. The current <= stop replays part, but not all, of that second.
        await redis.set(worker.CURSOR_KEY,100);calls=[]
        marker='Controlled same-watermark update'
        pages={1:{'data':{'Page':{'media':[copy.deepcopy(media[0]),copy.deepcopy(media[1])],'pageInfo':{'hasNextPage':True}}}},2:payload(media[2],100)}
        pages[1]['data']['Page']['media'][0]['updatedAt']=300
        pages[1]['data']['Page']['media'][1]['updatedAt']=100
        for m in [pages[1]['data']['Page']['media'][1],pages[2]['data']['Page']['media'][0]]:
            m['title']['english']=marker
        class BoundaryClient:
            async def fetch_page(self,page,sort):calls.append(page);return pages[page]
            async def close(self):pass
        async with engine.connect() as conn:
            tx=await conn.begin()
            try:
                factory=lambda:AsyncSession(bind=conn,expire_on_commit=False,join_transaction_mode='create_savepoint')
                with patch.object(worker,'AniListClient',BoundaryClient),patch.object(worker,'SessionLocal',factory):await worker.run()
                async with factory() as session:
                    applied=await session.scalar(select(Anime.title_en).where(Anime.anilist_id==media[1]['id']))
                    missed=await session.scalar(select(Anime.title_en).where(Anime.anilist_id==media[2]['id']))
                assert calls==[1] and applied==marker and missed!=marker and await redis.get(worker.CURSOR_KEY)=='300'
                results.append({'case':'late_equal_watermark_updates_across_pages','status':'FAIL','controlled_not_observed_in_live_import':True,'calls':calls,'cursor_before':'100','cursor_after':'300','equal_timestamp_update_on_first_page_applied':True,'equal_timestamp_update_on_next_page_not_applied':True,'recommendation':'Discuss replay overlap: continue until strictly older timestamps, not <=; add multi-page equal-watermark regression.'})
            finally:await tx.rollback()
    finally:
        if initial is None:await redis.delete(worker.CURSOR_KEY)
        else:await redis.set(worker.CURSOR_KEY,initial)
        await redis.aclose();await engine.dispose()
    (OUT/'local-checks.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
    for r in results:print(r['status'],r['case'])

asyncio.run(main())
