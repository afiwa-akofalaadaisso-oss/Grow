-- LOT 7 STAGING (growth-staging / yadwnvxkccgjtkicdfcn)
-- Objectif : ajouter les 6 colonnes attendues par main.py sur public.courriers_fiscaux_pme
--            (storage_bucket, storage_path, mime_type, file_size, file_sha256, lu_admin)
--            sans modifier RLS, FORCE RLS, les policies Lot 5 ni le bucket prive courriers-prives.
-- Idempotence semantique stricte + controles catalogue PostgreSQL 17.

BEGIN;

-- ============================================================================
-- 1. AJOUT IDEMPOTENT DES 6 COLONNES MANQUANTES (COMPATIBLE ANCIENNES LIGNES)
-- ============================================================================
ALTER TABLE public.courriers_fiscaux_pme
    ADD COLUMN IF NOT EXISTS storage_bucket text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS storage_path   text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS mime_type      text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS file_size      bigint NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS file_sha256    text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS lu_admin       integer NOT NULL DEFAULT 0;

-- Contrainte CHECK (file_size >= 0) idempotente meme si la colonne existait deja
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_constraint
         WHERE conrelid = 'public.courriers_fiscaux_pme'::regclass
           AND contype = 'c'
           AND conname = 'courriers_fiscaux_pme_file_size_check'
    ) THEN
        ALTER TABLE public.courriers_fiscaux_pme
            ADD CONSTRAINT courriers_fiscaux_pme_file_size_check CHECK (file_size >= 0);
    END IF;
END
$$;

-- ============================================================================
-- 2. PRESERVATION STRICTE DES PRIVILEGES TABLE ET COLONNES
-- ============================================================================
-- Revoquer tout privilege residuel eventuel au niveau colonne pour PUBLIC/anon
DO $$
DECLARE
    v_col text;
BEGIN
    FOR v_col IN
        SELECT column_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'courriers_fiscaux_pme'
    LOOP
        EXECUTE format(
            'REVOKE ALL (%I) ON TABLE public.courriers_fiscaux_pme FROM PUBLIC, anon',
            v_col
        );
    END LOOP;
END
$$;

-- ============================================================================
-- 3. CONTROLES BLOQUANTS CATALOGUE POSTGRESQL 17
-- ============================================================================
DO $$
DECLARE
    v_cnt integer;
    v_priv text;
    v_col record;
    v_expected_cols text[] := ARRAY[
        'id', 'entreprise_id', 'dossier_id', 'phone', 'direction', 'titre',
        'message', 'file_url', 'file_name', 'dossier_nom', 'periode', 'created_at',
        'storage_bucket', 'storage_path', 'mime_type', 'file_size', 'file_sha256', 'lu_admin'
    ];
    v_colname text;
BEGIN
    -- 3.1 Verification des 18 colonnes
    SELECT count(*) INTO v_cnt
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'courriers_fiscaux_pme';
    IF v_cnt <> 18 THEN
        RAISE EXCEPTION 'public.courriers_fiscaux_pme: 18 colonnes attendues, % trouvees', v_cnt;
    END IF;

    FOREACH v_colname IN ARRAY v_expected_cols LOOP
        IF NOT EXISTS (
            SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'courriers_fiscaux_pme'
               AND column_name = v_colname
        ) THEN
            RAISE EXCEPTION 'Colonne manquante sur public.courriers_fiscaux_pme: %', v_colname;
        END IF;
    END LOOP;

    -- 3.2 Verification contrainte CHECK (file_size >= 0) validee
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'public.courriers_fiscaux_pme'::regclass
           AND conname = 'courriers_fiscaux_pme_file_size_check'
           AND contype = 'c'
           AND convalidated = true
    ) THEN
        RAISE EXCEPTION 'Contrainte CHECK courriers_fiscaux_pme_file_size_check absente ou non validee';
    END IF;

    -- 3.3 Verification RLS + FORCE RLS + 2 policies Lot 5
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = 'courriers_fiscaux_pme'
           AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'RLS ou FORCE RLS manquant sur public.courriers_fiscaux_pme';
    END IF;

    SELECT count(*) INTO v_cnt
      FROM pg_policies
     WHERE schemaname = 'public' AND tablename = 'courriers_fiscaux_pme'
       AND policyname IN ('pme_select_own_courriers', 'pme_insert_own_courriers');
    IF v_cnt <> 2 THEN
        RAISE EXCEPTION 'Policies Lot 5 manquantes sur public.courriers_fiscaux_pme (% trouvees)', v_cnt;
    END IF;

    -- 3.4 Verification privileges table : PUBLIC/anon=aucun, authenticated=SELECT+INSERT seul, service_role=DML seul
    FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
        IF has_table_privilege('anon', 'public.courriers_fiscaux_pme', v_priv) THEN
            RAISE EXCEPTION 'Privilege interdit (%) pour anon sur courriers_fiscaux_pme', v_priv;
        END IF;
    END LOOP;

    IF NOT has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'SELECT')
       OR NOT has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'INSERT')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'UPDATE')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'DELETE')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'REFERENCES') THEN
        RAISE EXCEPTION 'Privileges table invalides pour authenticated sur courriers_fiscaux_pme';
    END IF;

    IF NOT has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'SELECT')
       OR NOT has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'INSERT')
       OR NOT has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'UPDATE')
       OR NOT has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'DELETE')
       OR has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'TRUNCATE')
       OR has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'REFERENCES')
       OR has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'TRIGGER')
       OR has_table_privilege('service_role', 'public.courriers_fiscaux_pme', 'MAINTAIN') THEN
        RAISE EXCEPTION 'Privileges table invalides pour service_role sur courriers_fiscaux_pme';
    END IF;

    -- 3.5 Verification privileges colonnes sur les 18 colonnes
    FOR v_col IN
        SELECT column_name
          FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = 'courriers_fiscaux_pme'
    LOOP
        IF has_column_privilege('anon', 'public.courriers_fiscaux_pme', v_col.column_name, 'SELECT')
           OR has_column_privilege('anon', 'public.courriers_fiscaux_pme', v_col.column_name, 'INSERT') THEN
            RAISE EXCEPTION 'Privilege colonne interdit pour anon sur %.%', 'courriers_fiscaux_pme', v_col.column_name;
        END IF;

        IF NOT has_column_privilege('authenticated', 'public.courriers_fiscaux_pme', v_col.column_name, 'SELECT')
           OR NOT has_column_privilege('authenticated', 'public.courriers_fiscaux_pme', v_col.column_name, 'INSERT')
           OR has_column_privilege('authenticated', 'public.courriers_fiscaux_pme', v_col.column_name, 'UPDATE')
           OR has_column_privilege('authenticated', 'public.courriers_fiscaux_pme', v_col.column_name, 'REFERENCES') THEN
            RAISE EXCEPTION 'Privilege colonne invalide pour authenticated sur %', v_col.column_name;
        END IF;

        IF NOT has_column_privilege('service_role', 'public.courriers_fiscaux_pme', v_col.column_name, 'SELECT')
           OR NOT has_column_privilege('service_role', 'public.courriers_fiscaux_pme', v_col.column_name, 'INSERT')
           OR NOT has_column_privilege('service_role', 'public.courriers_fiscaux_pme', v_col.column_name, 'UPDATE')
           OR has_column_privilege('service_role', 'public.courriers_fiscaux_pme', v_col.column_name, 'REFERENCES') THEN
            RAISE EXCEPTION 'Privilege colonne invalide pour service_role sur %', v_col.column_name;
        END IF;
    END LOOP;
END
$$;

COMMIT;
