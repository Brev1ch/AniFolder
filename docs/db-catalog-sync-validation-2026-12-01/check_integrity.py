"""Read-only exact integrity comparison against all captured AniList pages."""
import asyncio,csv,json,os,re
from pathlib import Path
import asyncpg
from app.workers.catalog_sync import map_media

OUT=Path(__file__).resolve().parent

async def main():
    pages=sorted(Path(os.environ['SYNC_RAW_PAGES']).glob('page-*.json'))
    media=[m for p in pages for m in json.loads(p.read_text())['data']['Page']['media']]
    ids=[m['id'] for m in media];assert len(ids)==len(set(ids))==4000
    expected={(m['id'],g) for m in media for g in m.get('genres',[])}
    db=await asyncpg.connect(os.environ['REVIEW_DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'))
    try:
        actual_ids={r[0] for r in await db.fetch('SELECT anilist_id FROM anime')}
        actual_links={(r[0],r[1]) for r in await db.fetch('SELECT a.anilist_id,g.name_en FROM anime_genres ag JOIN anime a ON a.id=ag.anime_id JOIN genres g ON g.id=ag.genre_id')}
        assert actual_ids==set(ids) and actual_links==expected
        columns='anilist_id,mal_id,title_ru,title_en,kind,status,episodes,aired_on,description,poster_url'
        actual={r['anilist_id']:dict(r) for r in await db.fetch('SELECT '+columns+' FROM anime')}
        for item in media:
            mapped=map_media(item)
            assert mapped is not None
            expected_row={k:v for k,v in mapped.items() if not k.startswith('_')}
            assert actual[item['id']]==expected_row, f"Mapped field mismatch for ID {item['id']}"
        sql=(OUT.parents[1]/'backend/migrations/sql/0001_initial.up.sql').read_text()
        dictionary=sql.split('INSERT INTO genres (name_en, name_ru) VALUES',1)[1].split(';',1)[0]
        expected_translations=dict(re.findall(r"\('([^']+)',\s*'([^']+)'\)",dictionary))
        assert len(expected_translations)==18
        actual_translations=dict(await db.fetch('SELECT name_en,name_ru FROM genres'))
        assert all(actual_translations.get(k)==v for k,v in expected_translations.items())
        assert await db.fetchval('SELECT count(*) FROM anime WHERE title_ru IS NOT NULL')==0
        result={'status':'PASS','captured_pages':len(pages),'captured_media':len(media),'database_anime':len(actual_ids),'mapped_fields_matched':len(actual),'seed_translations_verified':len(expected_translations),'missing_ids':len(set(ids)-actual_ids),'extra_ids':len(actual_ids-set(ids)),'expected_genre_links':len(expected),'actual_genre_links':len(actual_links),'missing_links':len(expected-actual_links),'extra_links':len(actual_links-expected)}
        (OUT/'integrity.json').write_text(json.dumps(result,indent=2)+'\n')
    finally:await db.close()
    log=Path(os.environ['PG_LOG_PATH']).read_text()
    lines=[line for line in log.splitlines() if ' catalog_sync_import ' in line]
    review={'scope':'isolated import database; PostgreSQL log through integrity check','log_lock_waits':True,'deadlock_timeout':'100ms','error_lines':sum('ERROR:' in line for line in lines),'long_lock_wait_lines':sum('still waiting for' in line for line in lines),'deadlock_lines':sum('deadlock detected' in line for line in lines),'statement_timeout_lines':sum('statement timeout' in line for line in lines),'lock_timeout_lines':sum('lock timeout' in line for line in lines)}
    samples=list(csv.DictReader((OUT/'db-monitor.csv').open()))
    gaps=[float(b['elapsed_seconds'])-float(a['elapsed_seconds']) for a,b in zip(samples,samples[1:])]
    review['actual_max_sampling_gap_seconds']=max(gaps,default=0)
    review['limitation']='Sampling does not prove absence of transient waits below the sample interval; log_lock_waits covers waits longer than 100ms.'
    (OUT/'server-log-review.json').write_text(json.dumps(review,indent=2)+'\n')
    print(json.dumps(result,indent=2));print(json.dumps(review,indent=2))

asyncio.run(main())
