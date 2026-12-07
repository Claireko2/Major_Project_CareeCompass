"""Conservative test-database migration for the two Career Compass staging tables.
Default: dry run, ML group only. No new concept records or review edits.
"""
import argparse
import os
from pathlib import Path
from uuid import UUID

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = 'career_compass_repair_test'
ML_GROUP = 'f8595428-55f0-40da-8d3b-daec832512d4'


def query(conn, sql, **params):
    return pd.read_sql(text(sql), conn, params=params)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(args):
    load_dotenv(ROOT / '.env')
    url = make_url(os.environ['DATABASE_URL'])
    # Reuse credentials, but never write to the original database.
    url = url.set(drivername='postgresql+psycopg', database=TEST_DB)
    engine = create_engine(url)
    out = ROOT / 'backups' / 'skill_group_repair_20261130'
    out.mkdir(parents=True, exist_ok=True)
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            require(conn.scalar(text('SELECT current_database()')) == TEST_DB,
                    'Wrong database')
            # Prevent concurrent changes during validation and the trial update.
            conn.execute(text('SET LOCAL lock_timeout = \'5s\''))
            conn.execute(text('''LOCK TABLE public.skills, public.skill_aliases,
                public.skill_concepts, public.skill_concept_reviews,
                staging.semantic_review, staging.concept_group_repair
                IN SHARE ROW EXCLUSIVE MODE'''))
            nullable = conn.scalar(text('''SELECT is_nullable
                FROM information_schema.columns WHERE table_schema='public'
                AND table_name='skills' AND column_name='concept_id' '''))
            require(nullable == 'YES', 'concept_id is not nullable; new concept schema needed')
            r = query(conn, '''SELECT * FROM staging.concept_group_repair''')
            a = query(conn, '''SELECT * FROM staging.semantic_review''')
            for col in ['db_skill_id', 'original_concept_id']:
                r[col] = r[col].map(lambda x: str(UUID(str(x))))
            require(not r.empty and not a.empty, 'Empty staging table')
            require(r.db_skill_id.is_unique, 'Duplicate staged skill UUID')
            require(r.decision.isin(['KEEP','REVIEW','SPLIT','REGROUP']).all(), 'Invalid concept decision')
            require(a.action.isin(['KEEP','REMOVE']).all(), 'Invalid alias action')
            require(not a.groupby(['skill_id','normalized_alias']).action.nunique().gt(1).any(), 'Conflicting alias actions')
            selected = r if args.all_groups else r[r.original_concept_id == ML_GROUP]
            require(not selected.empty, 'No selected concept records')
            live = query(conn, '''SELECT id::text AS db_skill_id, library_key, name,
                concept_id::text AS concept_id, is_active FROM public.skills''')
            require(live.db_skill_id.is_unique, 'Duplicate live UUID')
            live_by_id = live.set_index('db_skill_id')
            plan, skipped = [], []
            for cid, g in selected.groupby('original_concept_id'):
                decisions = set(g.decision)
                if decisions <= {'KEEP','REVIEW'}:
                    continue
                require(decisions in ({'SPLIT'}, {'REGROUP'}), f'Mixed decisions: {cid}')
                require(g.proposed_group.fillna('').str.strip().ne('').all(), f'Empty proposed group: {cid}')
                parts = list(g.groupby('proposed_group'))
                require(len(parts) > 1, f'No separation specified: {cid}')
                if decisions == {'SPLIT'}:
                    require(all(len(p) == 1 for _, p in parts), f'Invalid SPLIT: {cid}')
                ids = set(g.db_skill_id)
                require(ids <= set(live_by_id.index), f'Missing skill UUID: {cid}')
                actual = live[live.concept_id == cid]
                require(set(actual.db_skill_id) == ids, f'Stale/incomplete group (including inactive members): {cid}')
                for row in g.itertuples():
                    old = live_by_id.loc[row.db_skill_id]
                    require(old.library_key == row.library_key and old['name'] == row.skill_name and bool(old.is_active), f'Stale skill: {row.db_skill_id}')
                multi = [key for key, p in parts if len(p) > 1]
                if len(multi) > 1:
                    skipped.append({'concept_id': cid, 'reason': 'Multiple retained subgroups require new concept records'})
                    continue
                for key, p in parts:
                    target = cid if len(p) > 1 else None
                    for row in p.itertuples():
                        plan.append({'db_skill_id': row.db_skill_id, 'skill_name': row.skill_name,
                                     'library_key': row.library_key, 'old_concept': cid,
                                     'new_concept': target, 'proposed_group': key})
            require(plan, 'No eligible concept changes')
            plan_df = pd.DataFrame(plan)
            plan_df.to_csv(out / 'concept_migration_plan.csv', index=False)
            pd.DataFrame(skipped, columns=['concept_id','reason']).to_csv(out / 'skipped_concepts.csv', index=False)
            # Only explicit rejected aliases. Canonical names are never disabled here.
            # Default scope confines alias changes to the four ML skills.
            rejected = a[(a.action == 'REMOVE') & (a.alias_type != 'CANONICAL')].copy()
            if not args.all_groups:
                rejected = rejected[rejected.skill_id.isin(plan_df.library_key)]
            # Match source keys exactly, and match alias provenance. No fuzzy fallback.
            aliases = query(conn, '''SELECT a.id::text AS alias_id, s.library_key AS skill_id,
                a.normalized_alias, a.alias, a.alias_type, a.alias_source,
                a.is_approved, a.alias_status, a.library_version_id::text AS library_version_id
                FROM public.skill_aliases a JOIN public.skills s ON s.id=a.skill_id
                WHERE s.is_active IS TRUE''')
            keys = ['skill_id','normalized_alias','alias','alias_type','alias_source']
            matched = rejected[keys].drop_duplicates().merge(aliases, on=keys, how='left', indicator=True)
            missing = matched[matched['_merge'] == 'left_only']
            found = matched[matched['_merge'] == 'both']
            # Multiple versions are logged and intentionally disabled together: matcher reads all versions.
            disable = found[found.is_approved == True].drop_duplicates('alias_id')
            missing.to_csv(out / 'unmatched_alias_removals.csv', index=False)
            disable.to_csv(out / 'alias_migration_plan.csv', index=False)
            # Historical reviews are exported, not rewritten without their schema/semantics.
            reviews = query(conn, '''SELECT * FROM public.skill_concept_reviews''')
            affected = set(plan_df.db_skill_id)
            related = reviews[reviews.source_skill_id.astype(str).isin(affected) |
                              reviews.target_skill_id.astype(str).isin(affected)]
            related.to_csv(out / 'affected_concept_reviews.csv', index=False)
            print('Database:', TEST_DB)
            print('Selected concept groups:', plan_df.old_concept.nunique())
            print('Skill concept assignments to change:', sum(x['new_concept'] != x['old_concept'] for x in plan))
            print('Skipped concept groups:', len(skipped))
            print('Approved alias rows to disable:', len(disable))
            print('Unmatched rejected alias keys:', len(missing))
            print('Historical review rows requiring follow-up:', len(related))
            print('Reports:', out)
            if args.apply:
                require(not skipped or args.allow_partial, 'Skipped groups exist; inspect report or use --allow-partial')
                require(missing.empty or args.allow_unmatched, 'Unmatched aliases exist; inspect report or use --allow-unmatched')
            for row in plan:
                if row['new_concept'] == row['old_concept']:
                    continue
                result = conn.execute(text('''UPDATE public.skills
                    SET concept_id=CAST(:new_concept AS uuid)
                    WHERE id=CAST(:db_skill_id AS uuid)
                    AND concept_id=CAST(:old_concept AS uuid)'''), row)
                require(result.rowcount == 1, 'Unexpected skill update count')
            for row in disable.itertuples():
                result = conn.execute(text('''UPDATE public.skill_aliases
                    SET is_approved=FALSE WHERE id=CAST(:id AS uuid)
                    AND is_approved IS TRUE'''), {'id': row.alias_id})
                require(result.rowcount == 1, 'Unexpected alias update count')
            after = query(conn, '''SELECT id::text AS db_skill_id, concept_id::text AS concept_id
                FROM public.skills''').set_index('db_skill_id')
            for row in plan:
                actual = after.loc[row['db_skill_id'], 'concept_id']
                require((pd.isna(actual) if row['new_concept'] is None else actual == row['new_concept']),
                        f'Post-update concept mismatch: {row["db_skill_id"]}')
            # Force deferred constraints to be checked even in the rollback trial.
            conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
            if args.apply:
                tx.commit()
                print('COMMITTED to test database only.')
            else:
                tx.rollback()
                print('DRY RUN: trial updates rolled back. No committed database changes.')
        except BaseException:
            if tx.is_active:
                tx.rollback()
            raise
        finally:
            engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    parser.add_argument('--all-groups', action='store_true', help='Use all proposed concept groups and rejected aliases')
    parser.add_argument('--allow-partial', action='store_true', help='Permit skipped multi-subgroup concepts after reviewing report')
    parser.add_argument('--allow-unmatched', action='store_true', help='Permit unmatched alias keys after reviewing report')
    run(parser.parse_args())
