\set ON_ERROR_STOP on
SELECT version_num FROM alembic_version;
SELECT extname,extversion FROM pg_extension WHERE extname='pg_trgm';
SELECT c.relname,c.reltuples::bigint AS estimated_rows,c.relpages AS heap_pages
FROM pg_class c WHERE c.relname IN ('anime','users','user_anime','user_activity_p2026_11','comments_p2026') ORDER BY c.relname;
SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY tablename,indexname;
SELECT conrelid::regclass AS relation,conname,pg_get_constraintdef(oid) AS definition
FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2;
SELECT tgrelid::regclass AS relation,tgname,tgenabled,pg_get_triggerdef(oid) AS definition
FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1,2;
SELECT relid::regclass,parentrelid::regclass,isleaf,level FROM pg_partition_tree('user_activity');
SELECT relid::regclass,parentrelid::regclass,isleaf,level FROM pg_partition_tree('comments');
DO $$
DECLARE idx text;
BEGIN
    ASSERT (SELECT version_num FROM alembic_version)='0002';
    ASSERT (SELECT count(*) FROM anime)>=4000;
    ASSERT (SELECT count(*) FROM user_anime WHERE user_id=1)=600;
    ASSERT NOT EXISTS(SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid WHERE c.relnamespace='public'::regnamespace AND (NOT i.indisvalid OR NOT i.indisready)), 'Invalid index';
    FOREACH idx IN ARRAY ARRAY['user_anime_pkey','user_anime_user_status_idx','user_activity_user_created_idx','comments_topic_created_idx','reviews_anime_created_idx','topics_last_comment_idx','topics_anime_last_comment_idx'] LOOP
        ASSERT to_regclass(idx) IS NOT NULL, 'Missing expected index';
    END LOOP;
    ASSERT NOT (SELECT attnotnull FROM pg_attribute WHERE attrelid='reviews'::regclass AND attname='user_id');
    ASSERT (SELECT confdeltype FROM pg_constraint WHERE conrelid='reviews'::regclass AND conname='reviews_user_id_fkey')='n';
    ASSERT NOT EXISTS(SELECT 1 FROM user_activity_default), 'Unexpected DEFAULT activity';
    ASSERT NOT EXISTS(SELECT 1 FROM comments_default), 'Unexpected DEFAULT comments';
    ASSERT NOT EXISTS(SELECT 1 FROM topics WHERE comments_count<>300), 'Comment counters do not match fixtures';
    RAISE NOTICE 'PASS: migration head, workload, expected/valid indexes, SET NULL, partition routing, trigger counters';
END $$;
