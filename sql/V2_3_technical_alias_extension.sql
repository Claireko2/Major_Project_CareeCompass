
-- ============================================================
-- Career Compass V2.3
-- Technical Alias Extension
-- Target: career_compass_repair_test
-- ============================================================

BEGIN;


-- ============================================================
-- 1. VERIFY DATABASE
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


-- ============================================================
-- 2. CREATE TEMPORARY ALIAS PATCH TABLE
-- ============================================================

CREATE TEMP TABLE technical_alias_patch (

    library_key TEXT NOT NULL,
    alias TEXT NOT NULL,
    normalized_alias TEXT NOT NULL,
    operation TEXT NOT NULL,

    PRIMARY KEY (
        library_key,
        normalized_alias
    )

) ON COMMIT DROP;


-- ============================================================
-- 3. DEFINE REVIEWED TECHNICAL ALIASES
-- ============================================================

INSERT INTO technical_alias_patch VALUES

-- Amazon Web Services

(
    'KS120FG6YP8PQYYNQY9B',
    'AWS',
    'aws',
    'INSERT'
),

-- Application Programming Interface

(
    'KS1208P6ZMZ4N872Y7X5',
    'API',
    'api',
    'INSERT'
),

(
    'KS1208P6ZMZ4N872Y7X5',
    'APIs',
    'apis',
    'INSERT'
),

-- AWS SageMaker

(
    'ES2133DA6434CF028833',
    'SageMaker',
    'sagemaker',
    'INSERT'
),

(
    'ES2133DA6434CF028833',
    'Amazon SageMaker',
    'amazon sagemaker',
    'INSERT'
),

-- Transformer Machine Learning Model

(
    'ES2FF46EB7E3CD026AFA',
    'Transformer Models',
    'transformer models',
    'INSERT'
),

(
    'ES2FF46EB7E3CD026AFA',
    'transformer-based models',
    'transformer based models',
    'INSERT'
),

-- Large Language Modeling

(
    'ES2DCA677488DDF61152',
    'Large Language Model',
    'large language model',
    'INSERT'
),

(
    'ES2DCA677488DDF61152',
    'Large Language Models',
    'large language models',
    'INSERT'
),

-- Existing NLP alias

(
    'http://data.europa.eu/esco/skill/fff0e2cd-d0bd-4b02-9daf-158b79d9688a',
    'NLP',
    'nlp',
    'UPDATE'
);


-- ============================================================
-- 4. VALIDATE TARGET CANONICAL SKILLS
-- ============================================================

DO $$
BEGIN

    IF EXISTS (

        SELECT p.library_key

        FROM technical_alias_patch p

        LEFT JOIN public.skills s
            ON s.library_key = p.library_key
            AND s.is_active IS TRUE

        GROUP BY
            p.library_key,
            p.normalized_alias

        HAVING COUNT(s.id) <> 1

    ) THEN

        RAISE EXCEPTION
            'Missing, inactive or duplicate target skill';

    END IF;

END $$;


-- ============================================================
-- 5. CHECK EXISTING ALIAS AND CANONICAL COLLISIONS
-- ============================================================

DO $$
DECLARE
    conflict_details TEXT;
BEGIN

    WITH conflicts AS (

        -- Existing approved alias collision

        SELECT DISTINCT

            p.alias AS requested_alias,
            target.name AS target_skill,
            other.name AS conflicting_skill

        FROM technical_alias_patch p

        JOIN public.skills target
            ON target.library_key = p.library_key

        JOIN public.skill_aliases a
            ON (
                a.normalized_alias = p.normalized_alias
                OR LOWER(a.alias) = LOWER(p.alias)
                OR a.compact_alias =
                    REPLACE(p.normalized_alias, ' ', '')
            )

        JOIN public.skills other
            ON other.id = a.skill_id

        WHERE other.id <> target.id
          AND other.is_active IS TRUE
          AND a.is_approved IS TRUE
          AND a.alias_status = 'APPROVED'

        UNION

        -- Existing canonical name collision

        SELECT DISTINCT

            p.alias,
            target.name,
            other.name

        FROM technical_alias_patch p

        JOIN public.skills target
            ON target.library_key = p.library_key

        JOIN public.skills other
            ON (
                other.normalized_name = p.normalized_alias
                OR LOWER(other.name) = LOWER(p.alias)
            )

        WHERE other.id <> target.id
          AND other.is_active IS TRUE

    )

    SELECT STRING_AGG(

        requested_alias
        || ': '
        || target_skill
        || ' conflicts with '
        || conflicting_skill,

        '; '

    )

    INTO conflict_details

    FROM conflicts;


    IF conflict_details IS NOT NULL THEN

        RAISE EXCEPTION
            'Alias collision detected: %',
            conflict_details;

    END IF;

END $$;


-- ============================================================
-- 6. INSERT NEW REVIEWED ALIASES
-- ============================================================

INSERT INTO public.skill_aliases (

    id,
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

    gen_random_uuid(),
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
    NULL

FROM technical_alias_patch p

JOIN public.skills s
    ON s.library_key = p.library_key

WHERE p.operation = 'INSERT'
  AND s.is_active IS TRUE

-- Do not create duplicate alias associations.
-- Do not automatically overwrite existing review decisions.

AND NOT EXISTS (

    SELECT 1

    FROM public.skill_aliases a

    WHERE a.skill_id = s.id

    AND (
        a.normalized_alias = p.normalized_alias
        OR LOWER(a.alias) = LOWER(p.alias)
    )

);


-- ============================================================
-- 7. UPDATE EXISTING NLP ALIAS
-- ============================================================

UPDATE public.skill_aliases

SET
    alias_quality = 'SAFE',
    resolution_type = 'REVIEWED_SAFE'

WHERE id =
    '8e043445-5426-45ba-909d-6c00b1f6d2f2'::uuid

AND skill_id =
    '600bc604-9793-4e8b-bfcf-a4b1f705a36c'::uuid

AND normalized_alias = 'nlp'
AND is_approved IS TRUE
AND alias_status = 'APPROVED';


-- ============================================================
-- 8. VERIFY ALL REQUESTED ALIAS ASSOCIATIONS
-- ============================================================

DO $$
BEGIN

    IF EXISTS (

        SELECT 1

        FROM technical_alias_patch p

        JOIN public.skills s
            ON s.library_key = p.library_key

        WHERE NOT EXISTS (

            SELECT 1

            FROM public.skill_aliases a

            WHERE a.skill_id = s.id
              AND a.normalized_alias = p.normalized_alias
              AND a.is_approved IS TRUE
              AND a.alias_status = 'APPROVED'
              AND a.alias_quality = 'SAFE'
              AND a.resolution_type = 'REVIEWED_SAFE'
              AND a.alias_type IN (
                  'SOURCE_ALIAS',
                  'EXPLICIT_ALIAS'
              )

        )

    ) THEN

        RAISE EXCEPTION
            'One or more aliases were not successfully prepared';

    END IF;

END $$;


-- ============================================================
-- 9. DISPLAY FINAL VERIFICATION RESULTS
-- ============================================================

SELECT

    s.name AS canonical_skill,
    p.operation,
    a.alias,
    a.normalized_alias,
    a.compact_alias,
    a.alias_type,
    a.alias_source,
    a.alias_status,
    a.alias_quality,
    a.resolution_type,
    a.is_approved,

    CASE

        WHEN a.is_approved IS TRUE
         AND a.alias_status = 'APPROVED'
         AND a.alias_quality = 'SAFE'
         AND a.resolution_type = 'REVIEWED_SAFE'

        THEN 'PASS'

        ELSE 'FAIL'

    END AS verification_status

FROM technical_alias_patch p

JOIN public.skills s
    ON s.library_key = p.library_key

JOIN public.skill_aliases a
    ON a.skill_id = s.id
    AND a.normalized_alias = p.normalized_alias

ORDER BY s.name, a.alias;


-- ============================================================
-- END OF PREPARATION
--
-- Inspect the verification results.
-- Execute COMMIT separately if all records are correct.
-- Otherwise execute ROLLBACK.
-- ============================================================
