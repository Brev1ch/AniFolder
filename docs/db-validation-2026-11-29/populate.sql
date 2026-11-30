-- Deterministic synthetic workload. Only run on a NEW, EMPTY migrated DB.
-- Never truncates/deletes existing data. Requires PostgreSQL 16 + migrations 0001/0002.
\set ON_ERROR_STOP on
\timing on
BEGIN;
DO $$
DECLARE target text; pristine boolean;
BEGIN
    ASSERT (SELECT version_num FROM alembic_version) = '0002', 'Expected migration 0002';
    ASSERT NOT EXISTS (SELECT 1 FROM users), 'Expected empty users';
    ASSERT NOT EXISTS (SELECT 1 FROM anime), 'Expected empty anime';
    ASSERT NOT EXISTS (SELECT 1 FROM topics), 'Expected empty topics';
    -- A rolled-back test can leave empty tables with advanced identity sequences.
    FOREACH target IN ARRAY ARRAY['users','anime','topics'] LOOP
        EXECUTE format('SELECT last_value = 1 AND NOT is_called FROM %s',
                       pg_get_serial_sequence(target,'id')) INTO pristine;
        ASSERT pristine, 'Expected untouched identity sequences; create a fresh DB';
    END LOOP;
END $$;
-- Explicit historical/future partitions keep the fixed workload reproducible over time.
-- Use the same server/session TimeZone used when applying the migrations.
DO $$
DECLARE m date; y date; part text;
BEGIN
    FOR m IN SELECT generate_series(date '2026-11-01',date '2027-01-01',interval '1 month')::date LOOP
        part := 'user_activity_p' || to_char(m,'YYYY_MM');
        IF to_regclass(part) IS NULL THEN
            EXECUTE format('CREATE TABLE %I PARTITION OF user_activity FOR VALUES FROM (%L) TO (%L)',part,m,(m+interval '1 month')::date);
        END IF;
    END LOOP;
    FOR y IN SELECT generate_series(date '2026-01-01',date '2027-01-01',interval '1 year')::date LOOP
        part := 'comments_p' || to_char(y,'YYYY');
        IF to_regclass(part) IS NULL THEN
            EXECUTE format('CREATE TABLE %I PARTITION OF comments FOR VALUES FROM (%L) TO (%L)',part,y,(y+interval '1 year')::date);
        END IF;
    END LOOP;
END $$;
INSERT INTO anime(anilist_id,mal_id,title_en,title_ru,kind,status,episodes,aired_on,description)
SELECT 800000000+g,CASE WHEN g%7=0 THEN NULL ELSE 800000000+g END,
       'Volume Anime '||g,CASE WHEN g%5=0 THEN 'Synthetic translation '||g END,
       (ARRAY['tv','movie','ova','ona'])[1+g%4],'released',12,
       date '1995-01-01'+g%10000,repeat('Synthetic description. ',12)
FROM generate_series(1,6000) g ORDER BY g;
INSERT INTO anime_genres(anime_id,genre_id)
SELECT id,1+id%18 FROM anime UNION ALL SELECT id,1+(id+5)%18 FROM anime;
INSERT INTO users(username,email,password_hash,created_at)
SELECT 'volume_user'||g,'volume_user'||g||'@example.com','synthetic-not-a-login-hash',
       timestamptz '2026-01-01 00:00:00+00'
FROM generate_series(1,500) g ORDER BY g;
INSERT INTO user_anime(user_id,anime_id,status,score,episodes_watched,created_at,updated_at)
SELECT u,1+(u*13+n*7)%6000,
       (ARRAY['planned','watching','completed','on_hold','dropped']::list_status[])[1+n%5],
       CASE WHEN n%4=0 THEN NULL ELSE 1+(u+n)%10 END,0,
       timestamptz '2026-11-01 00:00:00+00',
       timestamptz '2026-11-15 00:00:00+00'+make_interval(secs=>(n-1)/3)
FROM generate_series(1,500) u CROSS JOIN generate_series(1,600) n ORDER BY u,n;
INSERT INTO user_activity(user_id,type,anime_id,payload,created_at)
SELECT u,'scored',1+(u*13+n*7)%6000,jsonb_build_object('score',1+(u+n)%10),
       timestamptz '2026-11-15 00:00:00+00'+make_interval(months=>(n-1)/200,secs=>((n-1)%200)/4)
FROM generate_series(1,500) u CROSS JOIN generate_series(1,600) n ORDER BY u,n;
INSERT INTO topics(author_id,anime_id,title,body,created_at,last_comment_at)
SELECT 1+g%500,1+(g*17)%6000,'Volume topic '||g,'Synthetic workload topic',
       timestamptz '2026-11-01 00:00:00+00',timestamptz '2026-11-01 00:00:00+00'
FROM generate_series(1,200) g ORDER BY g;
INSERT INTO comments(topic_id,author_id,body,created_at)
SELECT t,CASE WHEN n%7=0 THEN NULL ELSE 1+(t+n)%500 END,
       'Synthetic comment '||t||'/'||n,
       timestamptz '2026-11-15 00:00:00+00'+make_interval(months=>2*((n-1)/150),secs=>((n-1)%150)/3)
FROM generate_series(1,200) t CROSS JOIN generate_series(1,300) n ORDER BY t,n;
SELECT refresh_anime_stats();
COMMIT;
ANALYZE;
SELECT 'anime' AS relation,count(*) FROM anime
UNION ALL SELECT 'users',count(*) FROM users
UNION ALL SELECT 'user_anime',count(*) FROM user_anime
UNION ALL SELECT 'user_activity',count(*) FROM user_activity
UNION ALL SELECT 'topics',count(*) FROM topics
UNION ALL SELECT 'comments',count(*) FROM comments;
