-- Career Compass V2.5.1: seven reviewed alias updates.
-- Source: database_records.csv (V2.5 read-only audit).
-- Run the ENTIRE file in pgAdmin Query Tool on career_compass_repair_test.
-- Default is a dry run: the final ROLLBACK discards all changes.
-- After checking the output, change ONLY the final ROLLBACK to COMMIT
-- and rerun the entire file. Do not execute selections independently.
-- To reverse a committed repair, set direction below to REVERSE and
-- run a preview first. Reverse only if the expected post-repair state remains.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $$
BEGIN
    IF current_database() <> 'career_compass_repair_test' THEN
        RAISE EXCEPTION 'Wrong database: %', current_database();
    END IF;
    IF current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'Repair requires a writable test database transaction';
    END IF;
END $$;

CREATE TEMP TABLE cc_v251_mode (
    direction text NOT NULL CHECK (direction IN ('FORWARD', 'REVERSE'))
) ON COMMIT DROP;
INSERT INTO cc_v251_mode VALUES ('FORWARD');

CREATE TEMP TABLE cc_v251_plan (
    alias_id uuid PRIMARY KEY,
    skill_id uuid NOT NULL,
    canonical_name text NOT NULL,
    concept_id uuid,
    raw_alias text NOT NULL,
    normalized_alias text NOT NULL,
    compact_alias text,
    alias_type text NOT NULL,
    alias_source text,
    library_version_id uuid,
    old_status text NOT NULL,
    old_quality text NOT NULL,
    old_resolution text NOT NULL,
    old_approved boolean NOT NULL,
    new_status text NOT NULL,
    new_quality text NOT NULL,
    new_resolution text NOT NULL,
    new_approved boolean NOT NULL
) ON COMMIT DROP;

INSERT INTO cc_v251_plan VALUES
    ('c87a9e7b-f8b8-4e72-a475-f42b75fd896d', '7595064e-2ca7-47db-8a29-9350d0eeb312', 'conflict management', NULL, 'conflict resolution', 'conflict resolution', 'conflictresolution', 'EXPLICIT_ALIAS', 'embedding_text', NULL, 'APPROVED', 'CONTEXTUAL', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('84dcadf0-abe4-4e91-89e1-4aa8a9b11cce', '4e29dcc9-be35-4bba-b112-6b93b8c6914e', 'market analysis', NULL, 'market research', 'market research', 'marketresearch', 'EXPLICIT_ALIAS', 'embedding_text', NULL, 'APPROVED', 'CONTEXTUAL', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('84f62f42-422d-4bb8-9c2e-502deafa156c', 'a6849e66-acbf-491a-a3b8-7d9f9506ceea', 'maintain electronic equipment', NULL, 'Electrical Equipment', 'electrical equipment', 'electricalequipment', 'EXPLICIT_ALIAS', 'embedding_text', NULL, 'APPROVED', 'CONTEXTUAL', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('cabef433-c7be-4d2e-896f-fc2dbf5052e6', 'a866c4ad-d3fc-417f-adee-5b3b18aed6d0', 'perform minor repairs to equipment', NULL, 'equipment maintenance', 'equipment maintenance', 'equipmentmaintenance', 'EXPLICIT_ALIAS', 'embedding_text', NULL, 'APPROVED', 'CONTEXTUAL', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('833a05b5-5155-4c6b-8782-8bdaf7c3501c', '7b39752b-834d-4e28-8541-874946b65871', 'Transformation (Genetics)', NULL, 'Transformation', 'transformation', 'transformation', 'SOURCE_ALIAS', 'Lightcast', NULL, 'APPROVED', 'SOURCE_DERIVED', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('876599eb-e8f7-412b-93a9-613938e65991', '741ba9d5-6676-4a0f-8c61-a8d459ee1968', 'develop predictive models', NULL, 'evaluate models', 'evaluate models', 'evaluatemodels', 'SOURCE_ALIAS', 'ESCO', NULL, 'APPROVED', 'SOURCE_DERIVED', 'EXACT', TRUE, 'REJECTED', 'UNSAFE', 'EXACT', FALSE),
    ('c5b43979-9ffe-4799-92d8-a6b597fec88f', 'f359973e-1555-4de2-ba7c-4055d1c397a6', 'Data Cleansing', 'be1293ff-e743-48dd-b78f-94401cc201c2', 'data cleaning', 'data cleaning', 'datacleaning', 'EXPLICIT_ALIAS', 'reviewed_manual', NULL, 'APPROVED', 'CONTEXTUAL', 'EXACT', TRUE, 'APPROVED', 'SAFE', 'REVIEWED_SAFE', TRUE);

-- Resolve expected starting and desired finishing values for either direction.
CREATE TEMP VIEW cc_v251_transition AS
SELECT p.*,
       CASE WHEN m.direction = 'FORWARD' THEN old_status ELSE new_status END AS from_status,
       CASE WHEN m.direction = 'FORWARD' THEN old_quality ELSE new_quality END AS from_quality,
       CASE WHEN m.direction = 'FORWARD' THEN old_resolution ELSE new_resolution END AS from_resolution,
       CASE WHEN m.direction = 'FORWARD' THEN old_approved ELSE new_approved END AS from_approved,
       CASE WHEN m.direction = 'FORWARD' THEN new_status ELSE old_status END AS to_status,
       CASE WHEN m.direction = 'FORWARD' THEN new_quality ELSE old_quality END AS to_quality,
       CASE WHEN m.direction = 'FORWARD' THEN new_resolution ELSE old_resolution END AS to_resolution,
       CASE WHEN m.direction = 'FORWARD' THEN new_approved ELSE old_approved END AS to_approved
FROM pg_temp.cc_v251_plan p CROSS JOIN pg_temp.cc_v251_mode m;

-- Lock only targeted alias and parent skill rows while validating and updating.
DO $$
DECLARE
    n integer;
    change_record record;
BEGIN
    PERFORM a.id
    FROM public.skill_aliases a
    JOIN public.skills s ON s.id = a.skill_id
    JOIN pg_temp.cc_v251_plan p ON p.alias_id = a.id
    ORDER BY a.id
    FOR UPDATE OF a, s;

    SELECT count(*) INTO n
    FROM pg_temp.cc_v251_transition p
    JOIN public.skill_aliases a ON a.id = p.alias_id
    JOIN public.skills s ON s.id = a.skill_id
    WHERE a.skill_id = p.skill_id
      AND s.name = p.canonical_name
      AND s.is_active IS TRUE
      AND s.concept_id IS NOT DISTINCT FROM p.concept_id
      AND a.alias = p.raw_alias
      AND a.normalized_alias = p.normalized_alias
      AND a.compact_alias IS NOT DISTINCT FROM p.compact_alias
      AND a.alias_type::text = p.alias_type
      AND a.alias_source IS NOT DISTINCT FROM p.alias_source
      AND a.library_version_id IS NOT DISTINCT FROM p.library_version_id
      AND a.alias_status::text = p.from_status
      AND a.alias_quality::text = p.from_quality
      AND a.resolution_type::text = p.from_resolution
      AND a.is_approved = p.from_approved;

    IF n <> 7 THEN
        RAISE EXCEPTION 'Expected seven unchanged target records, found %. No repair applied. Check the audit / whether repair was already committed.', n;
    END IF;

    -- Both Data Cleaning records must still belong to the audited concept.
    IF NOT EXISTS (
        SELECT 1 FROM public.skill_aliases a
        JOIN public.skills s ON s.id = a.skill_id
        WHERE a.id = 'ec8fbf52-51df-4a69-a370-87f83f6e7605'::uuid
          AND s.id = 'fba5b9f4-351d-4003-a01b-ac8068e17036'::uuid
          AND s.concept_id = 'be1293ff-e743-48dd-b78f-94401cc201c2'::uuid
          AND s.is_active IS TRUE
          AND a.alias = 'data cleaning'
          AND a.is_approved IS TRUE
          AND a.alias_status = 'APPROVED'
          AND a.alias_quality = 'CONTEXTUAL'
          AND a.resolution_type = 'EXACT'
    ) THEN
        RAISE EXCEPTION 'Data Cleaning companion association changed. Review before proceeding.';
    END IF;

    UPDATE public.skill_aliases a
    SET alias_status = p.to_status,
        alias_quality = p.to_quality,
        resolution_type = p.to_resolution,
        is_approved = p.to_approved
    FROM pg_temp.cc_v251_transition p
    WHERE a.id = p.alias_id AND a.skill_id = p.skill_id;

    GET DIAGNOSTICS n = ROW_COUNT;
    IF n <> 7 THEN
        RAISE EXCEPTION 'Expected seven updates; got %', n;
    END IF;

    SELECT count(*) INTO n
    FROM public.skill_aliases a
    JOIN pg_temp.cc_v251_transition p ON a.id = p.alias_id
    WHERE a.alias_status::text = p.to_status
      AND a.alias_quality::text = p.to_quality
      AND a.resolution_type::text = p.to_resolution
      AND a.is_approved = p.to_approved;
    IF n <> 7 THEN
        RAISE EXCEPTION 'Post-update validation failed: % of 7', n;
    END IF;
    FOR change_record IN SELECT * FROM pg_temp.cc_v251_transition ORDER BY raw_alias LOOP
        RAISE NOTICE '% -> %: %/%/%/% becomes %/%/%/%',
            change_record.raw_alias, change_record.canonical_name,
            change_record.from_status, change_record.from_quality,
            change_record.from_resolution, change_record.from_approved,
            change_record.to_status, change_record.to_quality,
            change_record.to_resolution, change_record.to_approved;
    END LOOP;
    RAISE NOTICE 'All seven targeted alias rows updated and checked inside transaction.';
END $$;

-- View the old and resulting values. In preview mode these are rolled back.
SELECT p.alias_id, p.raw_alias, p.canonical_name,
       p.from_status, a.alias_status AS resulting_status,
       p.from_quality, a.alias_quality AS resulting_quality,
       p.from_resolution, a.resolution_type AS resulting_resolution,
       p.from_approved, a.is_approved AS resulting_approved,
       'PASS' AS validation
FROM pg_temp.cc_v251_transition p
JOIN public.skill_aliases a ON a.id = p.alias_id
ORDER BY p.raw_alias;

-- Remove the view before dropping its ON COMMIT DROP dependencies.
DROP VIEW pg_temp.cc_v251_transition;

-- PREVIEW ONLY. Change to COMMIT only after inspecting the seven expected rows.
COMMIT;
