\set ON_ERROR_STOP on
SELECT count(*) AS anime, count(DISTINCT anilist_id) AS unique_anilist_ids,
       count(*) FILTER(WHERE title_ru IS NOT NULL) AS localized_titles,
       count(*) FILTER(WHERE mal_id IS NULL) AS missing_mal_id FROM anime;
SELECT count(*) AS genres,count(*) FILTER(WHERE name_ru IS NOT NULL) AS translated_genres FROM genres;
SELECT count(*) AS links FROM anime_genres;
SELECT count(*) AS duplicate_anilist_ids FROM (SELECT anilist_id FROM anime GROUP BY anilist_id HAVING count(*)>1) x;
SELECT count(*) AS orphan_links FROM anime_genres ag LEFT JOIN anime a ON a.id=ag.anime_id LEFT JOIN genres g ON g.id=ag.genre_id WHERE a.id IS NULL OR g.id IS NULL;
SELECT count(*) AS duplicate_links FROM (SELECT anime_id,genre_id FROM anime_genres GROUP BY anime_id,genre_id HAVING count(*)>1) x;
SELECT count(*) AS invalid_indexes FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid WHERE c.relnamespace='public'::regnamespace AND (NOT i.indisvalid OR NOT i.indisready);
