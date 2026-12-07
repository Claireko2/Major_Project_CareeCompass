BEGIN;

-- ============================================================
-- 1. VERIFY TARGET DATABASE
-- ============================================================

DO $$
BEGIN

    IF current_database() <> 'career_compass_repair_test'
    THEN
        RAISE EXCEPTION 'Wrong database: %',
            current_database();
    END IF;

END $$;


-- ============================================================
-- 2. PREVENT CONCURRENT LIBRARY MODIFICATIONS
-- ============================================================

LOCK TABLE
    public.skills,
    public.skill_aliases,
    public.skill_source_mappings,
    public.skill_library_versions,
    public.skill_library_memberships
IN SHARE ROW EXCLUSIVE MODE;


-- ============================================================
-- 3. VALIDATE EXISTING RECORDS
-- ============================================================

DO $$
BEGIN

    -- Prevent duplicate migration.

    IF EXISTS (

        SELECT 1
        FROM public.skill_library_versions
        WHERE version_label = 'CC_CUSTOM_V2_4B'

    ) THEN

        RAISE EXCEPTION
            'V2.4B library version already exists';

    END IF;


    -- Prevent duplicate canonical skill.

    IF EXISTS (

        SELECT 1

        FROM public.skills

        WHERE library_key = 'CC_SE_0002'

        OR REGEXP_REPLACE(
            LOWER(name),
            '[^a-z0-9]',
            '',
            'g'
        ) IN (
            'net',
            'dotnet',
            'microsoftnet',
            'microsoftdotnet',
            'netplatform',
            'dotnetplatform'
        )

        OR normalized_name IN (
            '.net',
            'dotnet',
            'dot net'
        )

    ) THEN

        RAISE EXCEPTION
            'Existing .NET canonical record detected';

    END IF;


    -- Verify the incorrect Visual Basic alias is rejected.

    IF NOT EXISTS (

        SELECT 1

        FROM public.skill_aliases

        WHERE id =
            'b2ea2211-865d-460f-9754-c4a0a76b8a41'::uuid

          AND is_approved IS FALSE
          AND alias_status = 'REJECTED'
          AND alias_quality = 'UNSAFE'

    ) THEN

        RAISE EXCEPTION
            'Incorrect Visual Basic alias has not been rejected';

    END IF;


    -- Check competing approved aliases.

    IF EXISTS (

        SELECT 1

        FROM public.skill_aliases a

        JOIN public.skills s
            ON s.id = a.skill_id

        WHERE s.is_active IS TRUE

          AND a.is_approved IS TRUE

          AND a.alias_status = 'APPROVED'

          AND (

              LOWER(a.alias) IN (
                  '.net',
                  'dotnet',
                  'dot net'
              )

              OR a.normalized_alias IN (
                  '.net',
                  'dotnet',
                  'dot net'
              )

              OR a.compact_alias = 'dotnet'
          )

    ) THEN

        RAISE EXCEPTION
            'Competing approved .NET alias detected';

    END IF;

END $$;


-- ============================================================
-- 4. CREATE LIBRARY EXTENSION VERSION
-- ============================================================

INSERT INTO public.skill_library_versions (

    version_label,
    status,
    row_count,
    metadata

)

VALUES (

    'CC_CUSTOM_V2_4B',

    'importing',

    0,

    JSONB_BUILD_OBJECT(

        'source', 'Career Compass',

        'parent_experiment', 'V2.4A',

        'extension_type', 'custom_skills',

        'purpose', 'Fundamental software platform extension',

        'embedding_status', 'not_generated',

        'is_full_snapshot', FALSE

    )

);


-- ============================================================
-- 5. INSERT .NET CANONICAL SKILL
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

VALUES (

    'CC_SE_0002',

    '.NET',

    'dotnet',

    'Career Compass',

    '.NET software development platform',

    NULL,

    TRUE

);


-- ============================================================
-- 6. CREATE SOURCE MAPPING
-- ============================================================

INSERT INTO public.skill_source_mappings (

    skill_id,
    source_name,
    external_id,
    source_skill_name

)

SELECT

    id,

    'Career Compass',

    library_key,

    name

FROM public.skills

WHERE library_key = 'CC_SE_0002';


-- ============================================================
-- 7. CREATE LIBRARY MEMBERSHIP
-- ============================================================

INSERT INTO public.skill_library_memberships (

    library_version_id,
    skill_id

)

SELECT

    v.id,

    s.id

FROM public.skills s

CROSS JOIN public.skill_library_versions v

WHERE s.library_key = 'CC_SE_0002'

AND v.version_label = 'CC_CUSTOM_V2_4B';


-- ============================================================
-- 8. MARK EXTENSION READY
-- ============================================================

UPDATE public.skill_library_versions v

SET

    status = 'ready',

    row_count = (

        SELECT COUNT(*)

        FROM public.skill_library_memberships m

        WHERE m.library_version_id = v.id

    )

WHERE v.version_label = 'CC_CUSTOM_V2_4B';


-- ============================================================
-- 9. FINAL VERIFICATION
-- ============================================================

SELECT

    s.id AS db_skill_id,

    s.library_key,

    s.name AS canonical_skill,

    s.normalized_name,

    s.source_label,

    s.concept_id,

    s.is_active,

    m.source_name,

    m.external_id,

    v.version_label,

    v.status,

    v.row_count,

    CASE

        WHEN s.is_active IS TRUE

         AND s.normalized_name = 'dotnet'

         AND s.concept_id IS NULL

         AND m.external_id = s.library_key

         AND v.status = 'ready'

         AND v.row_count = 1

        THEN 'PASS'

        ELSE 'FAIL'

    END AS verification_status

FROM public.skills s

JOIN public.skill_source_mappings m

    ON m.skill_id = s.id

    AND m.source_name = 'Career Compass'

JOIN public.skill_library_memberships lm

    ON lm.skill_id = s.id

JOIN public.skill_library_versions v

    ON v.id = lm.library_version_id

WHERE s.library_key = 'CC_SE_0002'

AND v.version_label = 'CC_CUSTOM_V2_4B';


-- Inspect the result before committing.
-- COMMIT;