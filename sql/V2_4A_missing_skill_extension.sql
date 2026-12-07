
-- ============================================================
-- Career Compass V2.4A
-- Missing Skill Extension
-- General AI, ML and Software Engineering
-- ============================================================

BEGIN;


-- ============================================================
-- 1. VERIFY TARGET DATABASE
-- ============================================================

DO $$
BEGIN

    IF current_database() <> 'career_compass_repair_test'
    THEN
        RAISE EXCEPTION
            'Wrong database: %',
            current_database();
    END IF;

END $$;


-- Prevent concurrent modifications during migration.

LOCK TABLE
    public.skills,
    public.skill_aliases,
    public.skill_source_mappings,
    public.skill_library_versions,
    public.skill_library_memberships
IN SHARE ROW EXCLUSIVE MODE;


-- ============================================================
-- 2. DEFINE NEW CANONICAL SKILLS
-- ============================================================

CREATE TEMP TABLE new_skill_patch (

    library_key TEXT PRIMARY KEY,
    skill_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL UNIQUE

) ON COMMIT DROP;


INSERT INTO new_skill_patch VALUES

(
    'CC_ML_0001',
    'Model Fine-Tuning',
    'model fine tuning'
),

(
    'CC_ML_0002',
    'Model Deployment',
    'model deployment'
),

(
    'CC_AI_0001',
    'LangChain',
    'langchain'
),

(
    'CC_AI_0002',
    'Amazon Bedrock',
    'amazon bedrock'
),

(
    'CC_SE_0001',
    'API Development',
    'api development'
),

(
    'CC_NLP_0001',
    'Neural Machine Translation',
    'neural machine translation'
);


-- ============================================================
-- 3. DEFINE REVIEWED ALIASES
-- ============================================================

CREATE TEMP TABLE new_alias_patch (

    library_key TEXT NOT NULL
        REFERENCES new_skill_patch(library_key),

    alias TEXT NOT NULL,

    normalized_alias TEXT NOT NULL UNIQUE

) ON COMMIT DROP;


INSERT INTO new_alias_patch VALUES

(
    'CC_ML_0001',
    'Machine Learning Model Fine-Tuning',
    'machine learning model fine tuning'
),

(
    'CC_ML_0001',
    'ML Model Fine-Tuning',
    'ml model fine tuning'
),

(
    'CC_ML_0002',
    'Machine Learning Model Deployment',
    'machine learning model deployment'
),

(
    'CC_ML_0002',
    'ML Model Deployment',
    'ml model deployment'
),

(
    'CC_AI_0001',
    'Lang Chain',
    'lang chain'
),

(
    'CC_AI_0002',
    'AWS Bedrock',
    'aws bedrock'
),

(
    'CC_SE_0001',
    'Application Programming Interface Development',
    'application programming interface development'
);


-- ============================================================
-- 4. VALIDATE AGAINST EXISTING DATABASE RECORDS
-- ============================================================

DO $$
DECLARE

    conflict_details TEXT;

BEGIN

    -- Prevent accidentally running a committed migration twice.

    IF EXISTS (

        SELECT 1
        FROM public.skill_library_versions
        WHERE version_label = 'CC_CUSTOM_V2_4A'

    ) THEN

        RAISE EXCEPTION
            'CC_CUSTOM_V2_4A already exists. Verify previous migration.';

    END IF;


    -- Check duplicate library keys or canonical names.
    -- Includes inactive skills.

    SELECT STRING_AGG(

        p.skill_name
        || ' conflicts with '
        || s.name,

        '; '

    )

    INTO conflict_details

    FROM new_skill_patch p

    JOIN public.skills s
        ON s.library_key = p.library_key
        OR s.normalized_name = p.normalized_name
        OR LOWER(s.name) = LOWER(p.skill_name);


    IF conflict_details IS NOT NULL THEN

        RAISE EXCEPTION
            'Existing canonical skills: %',
            conflict_details;

    END IF;


    -- Check all proposed canonical names and aliases
    -- against existing approved aliases.

    WITH proposed_terms AS (

        SELECT
            skill_name AS term,
            normalized_name AS normalized_term

        FROM new_skill_patch

        UNION

        SELECT
            alias,
            normalized_alias

        FROM new_alias_patch

    )

    SELECT STRING_AGG(

        DISTINCT p.term || ' conflicts with ' || s.name,

        '; '

    )

    INTO conflict_details

    FROM proposed_terms p

    JOIN public.skill_aliases a

        ON a.normalized_alias = p.normalized_term
        OR LOWER(a.alias) = LOWER(p.term)
        OR a.compact_alias =
            REPLACE(p.normalized_term, ' ', '')

    JOIN public.skills s
        ON s.id = a.skill_id

    WHERE s.is_active IS TRUE
      AND a.is_approved IS TRUE
      AND a.alias_status = 'APPROVED';


    IF conflict_details IS NOT NULL THEN

        RAISE EXCEPTION
            'Existing approved alias collision: %',
            conflict_details;

    END IF;


    -- Check proposed aliases against existing canonical names.

    SELECT STRING_AGG(

        DISTINCT p.alias || ' conflicts with ' || s.name,

        '; '

    )

    INTO conflict_details

    FROM new_alias_patch p

    JOIN public.skills s

        ON s.normalized_name = p.normalized_alias
        OR LOWER(s.name) = LOWER(p.alias)
        OR REPLACE(s.normalized_name, ' ', '') =
           REPLACE(p.normalized_alias, ' ', '')

    WHERE s.is_active IS TRUE;


    IF conflict_details IS NOT NULL THEN

        RAISE EXCEPTION
            'Existing canonical name collision: %',
            conflict_details;

    END IF;


    -- Check collisions within the proposed extension.
    -- Same-skill variations are allowed.

    WITH proposed_terms AS (

        SELECT
            library_key,
            normalized_name AS term
        FROM new_skill_patch

        UNION

        SELECT
            library_key,
            normalized_alias
        FROM new_alias_patch

    )

    SELECT STRING_AGG(

        DISTINCT a.term || ' conflicts with ' || b.term,

        '; '

    )

    INTO conflict_details

    FROM proposed_terms a

    JOIN proposed_terms b
        ON a.library_key <> b.library_key
        AND REPLACE(a.term, ' ', '') =
            REPLACE(b.term, ' ', '');


    IF conflict_details IS NOT NULL THEN

        RAISE EXCEPTION
            'Internal extension collision: %',
            conflict_details;

    END IF;

END $$;


-- ============================================================
-- 5. CREATE CUSTOM LIBRARY VERSION
-- ============================================================

INSERT INTO public.skill_library_versions (

    version_label,
    status,
    row_count,
    metadata

)

VALUES (

    'CC_CUSTOM_V2_4A',

    'importing',

    0,

    JSONB_BUILD_OBJECT(

        'source', 'Career Compass',

        'extension_type', 'custom_skills',

        'parent_experiment', 'V2.3',

        'purpose',
        'Extend general AI and software engineering skills',

        'embedding_status', 'not_generated',

        'is_full_snapshot', FALSE

    )

);


-- ============================================================
-- 6. INSERT NEW CANONICAL SKILLS
-- ============================================================

INSERT INTO public.skills (

    library_key,
    name,
    normalized_name,
    source_label,
    embedding_text,
    concept_id,
    is_active

)

SELECT

    p.library_key,

    p.skill_name,

    p.normalized_name,

    'Career Compass',

    p.skill_name,

    NULL,

    TRUE

FROM new_skill_patch p;


-- ============================================================
-- 7. CREATE SOURCE MAPPINGS
-- ============================================================

INSERT INTO public.skill_source_mappings (

    skill_id,
    source_name,
    external_id,
    source_skill_name

)

SELECT

    s.id,

    'Career Compass',

    p.library_key,

    p.skill_name

FROM new_skill_patch p

JOIN public.skills s
    ON s.library_key = p.library_key;


-- ============================================================
-- 8. CREATE LIBRARY MEMBERSHIPS
-- ============================================================

INSERT INTO public.skill_library_memberships (

    library_version_id,
    skill_id

)

SELECT

    v.id,

    s.id

FROM new_skill_patch p

JOIN public.skills s
    ON s.library_key = p.library_key

CROSS JOIN public.skill_library_versions v

WHERE v.version_label = 'CC_CUSTOM_V2_4A';


-- ============================================================
-- 9. INSERT REVIEWED ALIASES
-- ============================================================

INSERT INTO public.skill_aliases (

    skill_id,

    alias,

    normalized_alias,

    compact_alias,

    alias_type,

    alias_source,

    alias_status,

    alias_quality,

    is_approved,

    resolution_type,

    library_version_id

)

SELECT

    s.id,

    p.alias,

    p.normalized_alias,

    REPLACE(p.normalized_alias, ' ', ''),

    'EXPLICIT_ALIAS',

    'manual_review',

    'APPROVED',

    'SAFE',

    TRUE,

    'REVIEWED_SAFE',

    v.id

FROM new_alias_patch p

JOIN public.skills s
    ON s.library_key = p.library_key

CROSS JOIN public.skill_library_versions v

WHERE v.version_label = 'CC_CUSTOM_V2_4A';


-- ============================================================
-- 10. VALIDATE COMPLETE INSERTION
-- ============================================================

DO $$
DECLARE

    version_id UUID;

    expected_skills INTEGER;

    expected_aliases INTEGER;

BEGIN

    SELECT id

    INTO STRICT version_id

    FROM public.skill_library_versions

    WHERE version_label = 'CC_CUSTOM_V2_4A';


    SELECT COUNT(*)

    INTO expected_skills

    FROM new_skill_patch;


    SELECT COUNT(*)

    INTO expected_aliases

    FROM new_alias_patch;


    -- Validate canonical skills.

    IF (

        SELECT COUNT(*)

        FROM public.skills s

        JOIN new_skill_patch p
            ON p.library_key = s.library_key

        WHERE s.is_active IS TRUE
          AND s.concept_id IS NULL
          AND s.source_label = 'Career Compass'
          AND s.name = p.skill_name
          AND s.normalized_name = p.normalized_name

    ) <> expected_skills THEN

        RAISE EXCEPTION
            'Canonical skill validation failed';

    END IF;


    -- Validate source mappings.

    IF (

        SELECT COUNT(*)

        FROM public.skill_source_mappings m

        JOIN public.skills s
            ON s.id = m.skill_id

        JOIN new_skill_patch p
            ON p.library_key = s.library_key

        WHERE m.source_name = 'Career Compass'
          AND m.external_id = p.library_key
          AND m.source_skill_name = p.skill_name

    ) <> expected_skills THEN

        RAISE EXCEPTION
            'Source mapping validation failed';

    END IF;


    -- Validate library memberships.

    IF (

        SELECT COUNT(*)

        FROM public.skill_library_memberships m

        JOIN public.skills s
            ON s.id = m.skill_id

        JOIN new_skill_patch p
            ON p.library_key = s.library_key

        WHERE m.library_version_id = version_id

    ) <> expected_skills THEN

        RAISE EXCEPTION
            'Library membership validation failed';

    END IF;


    -- Validate reviewed aliases.

    IF (

        SELECT COUNT(*)

        FROM public.skill_aliases a

        JOIN public.skills s
            ON s.id = a.skill_id

        JOIN new_alias_patch p

            ON p.library_key = s.library_key
            AND p.normalized_alias = a.normalized_alias

        WHERE a.library_version_id = version_id
          AND a.alias = p.alias
          AND a.is_approved IS TRUE
          AND a.alias_status = 'APPROVED'
          AND a.alias_quality = 'SAFE'
          AND a.resolution_type = 'REVIEWED_SAFE'

    ) <> expected_aliases THEN

        RAISE EXCEPTION
            'Reviewed alias validation failed';

    END IF;

END $$;


-- ============================================================
-- 11. MARK CUSTOM LIBRARY VERSION READY
-- ============================================================

UPDATE public.skill_library_versions v

SET

    status = 'ready',

    row_count = (

        SELECT COUNT(*)

        FROM public.skill_library_memberships m

        WHERE m.library_version_id = v.id

    )

WHERE v.version_label = 'CC_CUSTOM_V2_4A';


-- ============================================================
-- 12. FINAL VERIFICATION REPORT
-- ============================================================

SELECT

    v.version_label,

    v.status,

    v.row_count AS version_skill_count,

    s.id AS db_skill_id,

    s.library_key,

    s.name AS canonical_skill,

    s.source_label,

    s.concept_id,

    s.is_active,

    m.external_id AS source_external_id,

    STRING_AGG(

        DISTINCT a.alias,

        ' | '

    ) AS reviewed_aliases,

    COUNT(DISTINCT a.id) AS alias_count,

    CASE

        WHEN s.is_active IS TRUE

         AND s.concept_id IS NULL

         AND m.external_id = s.library_key

         AND v.status = 'ready'

        THEN 'PASS'

        ELSE 'FAIL'

    END AS verification_status

FROM public.skill_library_versions v

JOIN public.skill_library_memberships lm
    ON lm.library_version_id = v.id

JOIN public.skills s
    ON s.id = lm.skill_id

JOIN public.skill_source_mappings m
    ON m.skill_id = s.id
    AND m.source_name = 'Career Compass'

LEFT JOIN public.skill_aliases a
    ON a.skill_id = s.id
    AND a.library_version_id = v.id
    AND a.is_approved IS TRUE

WHERE v.version_label = 'CC_CUSTOM_V2_4A'

GROUP BY

    v.version_label,
    v.status,
    v.row_count,
    s.id,
    s.library_key,
    s.name,
    s.source_label,
    s.concept_id,
    s.is_active,
    m.external_id

ORDER BY s.library_key;


-- ============================================================
-- END OF PREPARATION
--
-- Inspect results before committing.
--
-- Execute COMMIT separately in the same Query Tool.
-- Execute ROLLBACK instead if validation fails.
-- ============================================================
