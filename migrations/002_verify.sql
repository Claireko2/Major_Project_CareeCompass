SELECT version_label,status,row_count,embedding_model,embedding_dimension FROM skill_library_versions ORDER BY imported_at DESC;
SELECT count(*) AS skills FROM skills;
SELECT count(*) AS memberships FROM skill_library_memberships;
SELECT count(*) AS vectors FROM skills WHERE embedding IS NOT NULL;
SELECT count(*) AS aliases FROM skill_aliases;
SELECT count(*) AS approved_aliases FROM skill_aliases WHERE is_approved;
SELECT count(*) AS source_mappings FROM skill_source_mappings;
SELECT name,source_label FROM skills WHERE normalized_name IN ('sql','power bi','python computer programming','powerquery') ORDER BY name;
SELECT normalized_alias,count(DISTINCT skill_id) AS skill_count FROM skill_aliases WHERE is_approved GROUP BY normalized_alias HAVING count(DISTINCT skill_id)>1 ORDER BY skill_count DESC LIMIT 25;
