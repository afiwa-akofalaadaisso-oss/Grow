-- LOT 5 STAGING HARDENED (growth-staging / yadwnvxkccgjtkicdfcn)
-- Source : chat_grow/supabase_migration_phase_b_conformite_rls.sql
-- Idempotence semantique stricte + controles catalogue PG17 + privileges minimaux (zero DROP destructif)

BEGIN;

-- ============================================================================
-- 1. TABLE : courriers_dossiers_campagnes (5 colonnes)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.courriers_dossiers_campagnes (
    id         text PRIMARY KEY,
    nom        text NOT NULL,
    periode    text NOT NULL,
    annee      integer NOT NULL CHECK (annee >= 2000 AND annee <= 2100),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_courriers_dossiers_annee
    ON public.courriers_dossiers_campagnes (annee, created_at DESC);

-- ============================================================================
-- 2. TABLE : courriers_fiscaux_pme (12 colonnes)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.courriers_fiscaux_pme (
    id            text PRIMARY KEY,
    entreprise_id uuid REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    dossier_id    text REFERENCES public.courriers_dossiers_campagnes(id) ON DELETE SET NULL,
    phone         text NOT NULL,
    direction     text NOT NULL CHECK (direction IN ('TO_PME', 'FROM_PME')),
    titre         text NOT NULL,
    message       text NOT NULL DEFAULT '',
    file_url      text NOT NULL DEFAULT '',
    file_name     text NOT NULL DEFAULT '',
    dossier_nom   text NOT NULL DEFAULT '',
    periode       text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_entreprise_date
    ON public.courriers_fiscaux_pme (entreprise_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_phone_date
    ON public.courriers_fiscaux_pme (phone, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_dossier
    ON public.courriers_fiscaux_pme (dossier_nom, direction);

-- ============================================================================
-- 3. TABLE : validations_fiscales_pme (7 colonnes)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.validations_fiscales_pme (
    entreprise_id uuid REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    phone         text NOT NULL,
    annee         integer NOT NULL CHECK (annee >= 2000 AND annee <= 2100),
    statut        text NOT NULL CHECK (statut IN ('PROPOSE', 'EN_ATTENTE', 'APPROUVE')),
    valide_par    text NOT NULL DEFAULT '',
    commentaire   text NOT NULL DEFAULT '',
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (phone, annee)
);

CREATE INDEX IF NOT EXISTS idx_validations_fiscales_entreprise
    ON public.validations_fiscales_pme (entreprise_id, annee);

-- ============================================================================
-- 4. TABLE : audit_journal_immuable (11 colonnes) + FONCTION & TRIGGER IMMUABLES
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.audit_journal_immuable (
    id            text PRIMARY KEY,
    entreprise_id uuid REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    phone         text NOT NULL,
    exercice      integer NOT NULL CHECK (exercice >= 0 AND exercice <= 2100),
    utilisateur   text NOT NULL,
    action        text NOT NULL,
    entite        text NOT NULL,
    valeur_avant  text NOT NULL DEFAULT '',
    valeur_apres  text NOT NULL DEFAULT '',
    regle_code    text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_audit_journal_entreprise_date
    ON public.audit_journal_immuable (entreprise_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_journal_phone_date
    ON public.audit_journal_immuable (phone, created_at DESC);

DO $$
DECLARE
    v_frec record;
BEGIN
    SELECT pg_get_userbyid(p.proowner) AS fowner, p.prosecdef, p.proconfig, p.prosrc
      INTO v_frec
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public' AND p.proname = 'prevent_audit_journal_mutation';

    IF FOUND THEN
        IF v_frec.fowner <> 'postgres'
           OR v_frec.prosecdef <> false
           OR NOT (coalesce(v_frec.proconfig, ARRAY[]::text[]) @> ARRAY['search_path=pg_catalog, public'])
           OR position('audit_journal_immuable est strictement append-only' in v_frec.prosrc) = 0 THEN
            RAISE EXCEPTION 'Fonction preexistante prevent_audit_journal_mutation incompatible';
        END IF;
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION public.prevent_audit_journal_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    RAISE EXCEPTION 'audit_journal_immuable est strictement append-only (modification et suppression interdites).';
END;
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
         WHERE tgrelid = 'public.audit_journal_immuable'::regclass
           AND tgname = 'trg_audit_journal_immutable'
           AND NOT tgisinternal
    ) THEN
        CREATE TRIGGER trg_audit_journal_immutable
            BEFORE UPDATE OR DELETE ON public.audit_journal_immuable
            FOR EACH ROW
            EXECUTE FUNCTION public.prevent_audit_journal_mutation();
    END IF;
END
$$;

-- ============================================================================
-- 5. RLS ENABLE + FORCE & PRIVILEGES MINIMAUX PG17
-- ============================================================================
ALTER TABLE public.courriers_dossiers_campagnes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.courriers_dossiers_campagnes FORCE ROW LEVEL SECURITY;

ALTER TABLE public.courriers_fiscaux_pme ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.courriers_fiscaux_pme FORCE ROW LEVEL SECURITY;

ALTER TABLE public.validations_fiscales_pme ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.validations_fiscales_pme FORCE ROW LEVEL SECURITY;

ALTER TABLE public.audit_journal_immuable ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_journal_immuable FORCE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE
    public.courriers_dossiers_campagnes,
    public.courriers_fiscaux_pme,
    public.validations_fiscales_pme,
    public.audit_journal_immuable
FROM PUBLIC, anon, authenticated, service_role;

-- Revocation explicite des privileges residuels au niveau des colonnes
DO $$
DECLARE
    v_col record;
BEGIN
    FOR v_col IN
        SELECT table_name, column_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable')
    LOOP
        EXECUTE format(
            'REVOKE ALL (%I) ON TABLE public.%I FROM PUBLIC, anon, authenticated, service_role',
            v_col.column_name, v_col.table_name
        );
    END LOOP;
END
$$;

-- service_role : DML strictement necessaire (append-only sans UPDATE/DELETE sur audit_journal_immuable)
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.courriers_dossiers_campagnes,
    public.courriers_fiscaux_pme,
    public.validations_fiscales_pme
TO service_role;

GRANT SELECT, INSERT ON TABLE public.audit_journal_immuable TO service_role;

-- authenticated : droits gouvernes par RLS (aucun droit sur courriers_dossiers_campagnes)
GRANT SELECT, INSERT ON TABLE public.courriers_fiscaux_pme TO authenticated;
GRANT SELECT ON TABLE public.validations_fiscales_pme TO authenticated;
GRANT SELECT ON TABLE public.audit_journal_immuable TO authenticated;

-- Fonction trigger : revoquer PUBLIC/anon/authenticated
REVOKE ALL ON FUNCTION public.prevent_audit_journal_mutation() FROM PUBLIC, anon, authenticated;

-- ============================================================================
-- 6. POLICIES RLS IDEMPOTENTES (SANS DROP DESTRUCTIF)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'courriers_fiscaux_pme'
           AND policyname = 'pme_select_own_courriers'
    ) THEN
        CREATE POLICY pme_select_own_courriers
            ON public.courriers_fiscaux_pme
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'courriers_fiscaux_pme'
           AND policyname = 'pme_insert_own_courriers'
    ) THEN
        CREATE POLICY pme_insert_own_courriers
            ON public.courriers_fiscaux_pme
            FOR INSERT
            TO authenticated
            WITH CHECK (
                direction = 'FROM_PME'
                AND entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'validations_fiscales_pme'
           AND policyname = 'pme_select_own_validations'
    ) THEN
        CREATE POLICY pme_select_own_validations
            ON public.validations_fiscales_pme
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'audit_journal_immuable'
           AND policyname = 'pme_select_own_audit'
    ) THEN
        CREATE POLICY pme_select_own_audit
            ON public.audit_journal_immuable
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN (auth.jwt() -> 'app_metadata' ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;
END
$$;

-- ============================================================================
-- 7. CONTROLES CATALOGUE EXHAUSTIFS PG17 (BLOQUANTS SI DIVERGENCE)
-- ============================================================================
DO $$
DECLARE
    v_cnt integer;
    v_rec record;
    v_exp record;
    v_col record;
    v_tbl_short text;
    v_tbl text;
    v_role text;
    v_priv text;
BEGIN
    -- 7.0 Proprietaires, RLS ENABLE + FORCE, nombre exact de colonnes
    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_dossiers_campagnes',  5),
            ('courriers_fiscaux_pme',        12),
            ('validations_fiscales_pme',      7),
            ('audit_journal_immuable',       11)
        ) AS t(t_name, t_cols)
    LOOP
        SELECT pg_get_userbyid(c.relowner) AS owner, c.relrowsecurity, c.relforcerowsecurity
          INTO v_rec
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_exp.t_name;
        IF NOT FOUND OR v_rec.owner <> 'postgres' OR v_rec.relrowsecurity <> true OR v_rec.relforcerowsecurity <> true THEN
            RAISE EXCEPTION 'Table % invalide (owner/RLS/FORCE)', v_exp.t_name;
        END IF;

        SELECT count(*) INTO v_cnt FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = v_exp.t_name;
        IF v_cnt <> v_exp.t_cols THEN
            RAISE EXCEPTION 'public.%: % colonnes attendues, % trouvees', v_exp.t_name, v_exp.t_cols, v_cnt;
        END IF;
    END LOOP;

    -- 7.1 Verification individuelle des 35 colonnes
    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_dossiers_campagnes', 'id',         'text',        'NO', NULL),
            ('courriers_dossiers_campagnes', 'nom',        'text',        'NO', NULL),
            ('courriers_dossiers_campagnes', 'periode',    'text',        'NO', NULL),
            ('courriers_dossiers_campagnes', 'annee',      'int4',        'NO', NULL),
            ('courriers_dossiers_campagnes', 'created_at', 'timestamptz', 'NO', 'now()'),
            ('courriers_fiscaux_pme', 'id',            'text',        'NO',  NULL),
            ('courriers_fiscaux_pme', 'entreprise_id', 'uuid',        'YES', NULL),
            ('courriers_fiscaux_pme', 'dossier_id',    'text',        'YES', NULL),
            ('courriers_fiscaux_pme', 'phone',         'text',        'NO',  NULL),
            ('courriers_fiscaux_pme', 'direction',     'text',        'NO',  NULL),
            ('courriers_fiscaux_pme', 'titre',         'text',        'NO',  NULL),
            ('courriers_fiscaux_pme', 'message',       'text',        'NO',  '''''::text'),
            ('courriers_fiscaux_pme', 'file_url',      'text',        'NO',  '''''::text'),
            ('courriers_fiscaux_pme', 'file_name',     'text',        'NO',  '''''::text'),
            ('courriers_fiscaux_pme', 'dossier_nom',   'text',        'NO',  '''''::text'),
            ('courriers_fiscaux_pme', 'periode',       'text',        'NO',  '''''::text'),
            ('courriers_fiscaux_pme', 'created_at',    'timestamptz', 'NO',  'now()'),
            ('validations_fiscales_pme', 'entreprise_id', 'uuid',        'YES', NULL),
            ('validations_fiscales_pme', 'phone',         'text',        'NO',  NULL),
            ('validations_fiscales_pme', 'annee',         'int4',        'NO',  NULL),
            ('validations_fiscales_pme', 'statut',        'text',        'NO',  NULL),
            ('validations_fiscales_pme', 'valide_par',    'text',        'NO',  '''''::text'),
            ('validations_fiscales_pme', 'commentaire',   'text',        'NO',  '''''::text'),
            ('validations_fiscales_pme', 'updated_at',    'timestamptz', 'NO',  'now()'),
            ('audit_journal_immuable', 'id',            'text',        'NO',  NULL),
            ('audit_journal_immuable', 'entreprise_id', 'uuid',        'YES', NULL),
            ('audit_journal_immuable', 'phone',         'text',        'NO',  NULL),
            ('audit_journal_immuable', 'exercice',      'int4',        'NO',  NULL),
            ('audit_journal_immuable', 'utilisateur',   'text',        'NO',  NULL),
            ('audit_journal_immuable', 'action',        'text',        'NO',  NULL),
            ('audit_journal_immuable', 'entite',        'text',        'NO',  NULL),
            ('audit_journal_immuable', 'valeur_avant',  'text',        'NO',  '''''::text'),
            ('audit_journal_immuable', 'valeur_apres',  'text',        'NO',  '''''::text'),
            ('audit_journal_immuable', 'regle_code',    'text',        'NO',  '''''::text'),
            ('audit_journal_immuable', 'created_at',    'timestamptz', 'NO',  'now()')
        ) AS c(t_name, c_name, c_udt, c_null, c_def)
    LOOP
        SELECT udt_name, is_nullable, column_default
          INTO v_col
          FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = v_exp.t_name AND column_name = v_exp.c_name;
        IF NOT FOUND
           OR v_col.udt_name <> v_exp.c_udt
           OR v_col.is_nullable <> v_exp.c_null
           OR v_col.column_default IS DISTINCT FROM v_exp.c_def THEN
            RAISE EXCEPTION '%.% incompatible', v_exp.t_name, v_exp.c_name;
        END IF;
    END LOOP;

    -- 7.2 PK, FK (ON DELETE), CHECK (convalidated=true, condeferrable=false, condeferred=false)
    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_dossiers_campagnes', 'p', 'PRIMARY KEY (id)'),
            ('courriers_fiscaux_pme',        'p', 'PRIMARY KEY (id)'),
            ('validations_fiscales_pme',     'p', 'PRIMARY KEY (phone, annee)'),
            ('audit_journal_immuable',       'p', 'PRIMARY KEY (id)')
        ) AS pk(t_name, c_type, c_def)
    LOOP
        SELECT convalidated, condeferrable, condeferred, pg_get_constraintdef(oid) AS def
          INTO v_rec FROM pg_constraint
         WHERE conrelid = ('public.' || v_exp.t_name)::regclass AND contype = v_exp.c_type;
        IF NOT FOUND OR v_rec.convalidated <> true OR v_rec.condeferrable <> false OR v_rec.condeferred <> false
           OR v_rec.def <> v_exp.c_def THEN
            RAISE EXCEPTION 'PK invalide sur %', v_exp.t_name;
        END IF;
    END LOOP;

    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_fiscaux_pme',    'entreprises',                  'r', 'FOREIGN KEY (entreprise_id) REFERENCES entreprises(id) ON DELETE RESTRICT'),
            ('courriers_fiscaux_pme',    'courriers_dossiers_campagnes', 'n', 'FOREIGN KEY (dossier_id) REFERENCES courriers_dossiers_campagnes(id) ON DELETE SET NULL'),
            ('validations_fiscales_pme', 'entreprises',                  'r', 'FOREIGN KEY (entreprise_id) REFERENCES entreprises(id) ON DELETE RESTRICT'),
            ('audit_journal_immuable',   'entreprises',                  'r', 'FOREIGN KEY (entreprise_id) REFERENCES entreprises(id) ON DELETE RESTRICT')
        ) AS fk(t_name, ref_t, del_t, fk_def)
    LOOP
        SELECT convalidated, condeferrable, condeferred, confrelid::regclass::text AS ref_tbl, confdeltype, pg_get_constraintdef(oid) AS def
          INTO v_rec FROM pg_constraint
         WHERE conrelid = ('public.' || v_exp.t_name)::regclass
           AND contype = 'f'
           AND pg_get_constraintdef(oid) = v_exp.fk_def;
        IF NOT FOUND OR v_rec.convalidated <> true OR v_rec.condeferrable <> false OR v_rec.condeferred <> false
           OR v_rec.ref_tbl <> v_exp.ref_t OR v_rec.confdeltype <> v_exp.del_t THEN
            RAISE EXCEPTION 'FK invalide sur %: %', v_exp.t_name, v_exp.fk_def;
        END IF;
    END LOOP;

    -- CHECK constraints : verification individuelle des 5 expressions exactes
    SELECT count(*) INTO v_cnt FROM pg_constraint
     WHERE conrelid IN (
         'public.courriers_dossiers_campagnes'::regclass,
         'public.courriers_fiscaux_pme'::regclass,
         'public.validations_fiscales_pme'::regclass,
         'public.audit_journal_immuable'::regclass
     ) AND contype = 'c';
    IF v_cnt <> 5 THEN
        RAISE EXCEPTION '5 contraintes CHECK attendues, % trouvees', v_cnt;
    END IF;

    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_dossiers_campagnes', 'CHECK (((annee >= 2000) AND (annee <= 2100)))'),
            ('courriers_fiscaux_pme',        'CHECK ((direction = ANY (ARRAY[''TO_PME''::text, ''FROM_PME''::text])))'),
            ('validations_fiscales_pme',     'CHECK (((annee >= 2000) AND (annee <= 2100)))'),
            ('validations_fiscales_pme',     'CHECK ((statut = ANY (ARRAY[''PROPOSE''::text, ''EN_ATTENTE''::text, ''APPROUVE''::text])))'),
            ('audit_journal_immuable',       'CHECK (((exercice >= 0) AND (exercice <= 2100)))')
        ) AS chk(t_name, c_def)
    LOOP
        SELECT convalidated, condeferrable, condeferred, pg_get_constraintdef(oid) AS def
          INTO v_rec FROM pg_constraint
         WHERE conrelid = ('public.' || v_exp.t_name)::regclass
           AND contype = 'c'
           AND regexp_replace(pg_get_constraintdef(oid), '\s+', ' ', 'g') = v_exp.c_def;
        IF NOT FOUND OR v_rec.convalidated <> true OR v_rec.condeferrable <> false OR v_rec.condeferred <> false THEN
            RAISE EXCEPTION 'CHECK invalide sur %: attendu %', v_exp.t_name, v_exp.c_def;
        END IF;
    END LOOP;

    -- 7.3 Index : exactement 11 index au total (4 PK + 7 explicites), aucun index supplementaire
    SELECT count(*) INTO v_cnt
      FROM pg_indexes
     WHERE schemaname = 'public'
       AND tablename IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable');
    IF v_cnt <> 11 THEN
        RAISE EXCEPTION '11 index attendus au total (4 PK + 7 explicites), % trouves', v_cnt;
    END IF;
    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_dossiers_campagnes', 'idx_courriers_dossiers_annee',         'CREATE INDEX idx_courriers_dossiers_annee ON public.courriers_dossiers_campagnes USING btree (annee, created_at DESC)'),
            ('courriers_fiscaux_pme',        'idx_courriers_fiscaux_entreprise_date','CREATE INDEX idx_courriers_fiscaux_entreprise_date ON public.courriers_fiscaux_pme USING btree (entreprise_id, created_at DESC)'),
            ('courriers_fiscaux_pme',        'idx_courriers_fiscaux_phone_date',     'CREATE INDEX idx_courriers_fiscaux_phone_date ON public.courriers_fiscaux_pme USING btree (phone, created_at DESC)'),
            ('courriers_fiscaux_pme',        'idx_courriers_fiscaux_dossier',        'CREATE INDEX idx_courriers_fiscaux_dossier ON public.courriers_fiscaux_pme USING btree (dossier_nom, direction)'),
            ('validations_fiscales_pme',     'idx_validations_fiscales_entreprise',  'CREATE INDEX idx_validations_fiscales_entreprise ON public.validations_fiscales_pme USING btree (entreprise_id, annee)'),
            ('audit_journal_immuable',       'idx_audit_journal_entreprise_date',    'CREATE INDEX idx_audit_journal_entreprise_date ON public.audit_journal_immuable USING btree (entreprise_id, created_at DESC)'),
            ('audit_journal_immuable',       'idx_audit_journal_phone_date',         'CREATE INDEX idx_audit_journal_phone_date ON public.audit_journal_immuable USING btree (phone, created_at DESC)')
        ) AS idx(t_name, i_name, i_def)
    LOOP
        SELECT am.amname, i.indisunique, i.indisvalid, i.indisready, pg_get_indexdef(i.indexrelid) AS idef, pg_get_userbyid(c.relowner) AS iowner
          INTO v_rec
          FROM pg_index i
          JOIN pg_class c ON c.oid = i.indexrelid
          JOIN pg_am am ON am.oid = c.relam
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_exp.i_name
           AND i.indrelid = ('public.' || v_exp.t_name)::regclass;
        IF NOT FOUND OR v_rec.amname <> 'btree' OR v_rec.indisvalid <> true OR v_rec.indisready <> true
           OR v_rec.indisunique <> false OR v_rec.idef <> v_exp.i_def OR v_rec.iowner <> 'postgres' THEN
            RAISE EXCEPTION 'Index % invalide', v_exp.i_name;
        END IF;
    END LOOP;

    -- 7.4 Fonction trigger (search_path fixe) et trigger actif
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = 'prevent_audit_journal_mutation'
          AND pg_get_userbyid(p.proowner) = 'postgres'
          AND p.prosecdef = false
          AND p.proconfig @> ARRAY['search_path=pg_catalog, public']
    ) THEN
        RAISE EXCEPTION 'Fonction prevent_audit_journal_mutation invalide ou search_path absent';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
         WHERE tgrelid = 'public.audit_journal_immuable'::regclass
           AND tgname = 'trg_audit_journal_immutable'
           AND tgenabled = 'O'
           AND NOT tgisinternal
           AND pg_get_triggerdef(oid) ~ '^CREATE TRIGGER trg_audit_journal_immutable BEFORE DELETE OR UPDATE ON (public\.)?audit_journal_immuable FOR EACH ROW EXECUTE FUNCTION (public\.)?prevent_audit_journal_mutation\(\)$'
    ) THEN
        RAISE EXCEPTION 'Trigger trg_audit_journal_immutable invalide: %', coalesce((SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid='public.audit_journal_immuable'::regclass AND tgname='trg_audit_journal_immutable'), 'ABSENT');
    END IF;

    -- 7.5 Policies RLS exactes (4 policies attendues, aucune policy en trop)
    SELECT count(*) INTO v_cnt FROM pg_policies
     WHERE schemaname = 'public'
       AND tablename IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable');
    IF v_cnt <> 4 THEN
        RAISE EXCEPTION '4 policies RLS attendues sur Lot 5, % trouvees', v_cnt;
    END IF;

    FOR v_exp IN
        SELECT * FROM (VALUES
            ('courriers_fiscaux_pme',    'pme_select_own_courriers',    'SELECT', true,  false, false),
            ('courriers_fiscaux_pme',    'pme_insert_own_courriers',    'INSERT', false, true,  true),
            ('validations_fiscales_pme', 'pme_select_own_validations',  'SELECT', true,  false, false),
            ('audit_journal_immuable',   'pme_select_own_audit',        'SELECT', true,  false, false)
        ) AS pol(t_name, p_name, p_cmd, has_qual, has_wc, req_dir)
    LOOP
        SELECT qual, with_check
          INTO v_rec
          FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = v_exp.t_name
           AND policyname = v_exp.p_name
           AND cmd = v_exp.p_cmd
           AND roles = ARRAY['authenticated']::name[];
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Policy RLS % manquante ou roles/cmd invalides', v_exp.p_name;
        END IF;

        IF v_exp.has_qual THEN
            IF v_rec.qual IS NULL
               OR v_rec.with_check IS NOT NULL
               OR position('entreprise_id IS NOT NULL' in v_rec.qual) = 0
               OR position('auth.jwt()' in v_rec.qual) = 0
               OR position('app_metadata' in v_rec.qual) = 0
               OR position('^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' in v_rec.qual) = 0
               OR position('::uuid' in v_rec.qual) = 0 THEN
                RAISE EXCEPTION 'Expression USING invalide sur policy %: %', v_exp.p_name, coalesce(v_rec.qual, 'NULL');
            END IF;
        END IF;

        IF v_exp.has_wc THEN
            IF v_rec.qual IS NOT NULL
               OR v_rec.with_check IS NULL
               OR position('entreprise_id IS NOT NULL' in v_rec.with_check) = 0
               OR position('auth.jwt()' in v_rec.with_check) = 0
               OR position('app_metadata' in v_rec.with_check) = 0
               OR position('^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' in v_rec.with_check) = 0
               OR position('::uuid' in v_rec.with_check) = 0
               OR (v_exp.req_dir AND position('FROM_PME' in v_rec.with_check) = 0) THEN
                RAISE EXCEPTION 'Expression WITH CHECK invalide sur policy %: %', v_exp.p_name, coalesce(v_rec.with_check, 'NULL');
            END IF;
        END IF;
    END LOOP;

    -- 7.6 Privileges effectifs PG17 (table + colonne + WITH GRANT OPTION + roles)
    -- anon : zero droit sur les 4 tables
    FOREACH v_tbl_short IN ARRAY ARRAY['courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable'] LOOP
        v_tbl := 'public.' || v_tbl_short;
        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('anon', v_tbl, v_priv)
               OR has_table_privilege('anon', v_tbl, v_priv || ' WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege interdit (%) pour anon sur %', v_priv, v_tbl;
            END IF;
        END LOOP;
        FOR v_col IN SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = v_tbl_short LOOP
            FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES'] LOOP
                IF has_column_privilege('anon', v_tbl, v_col.column_name, v_priv) THEN
                    RAISE EXCEPTION 'Privilege colonne interdit (%) pour anon sur %.%', v_priv, v_tbl, v_col.column_name;
                END IF;
            END LOOP;
        END LOOP;
    END LOOP;

    -- authenticated : zero sur campagnes ; SELECT+INSERT sur courriers ; SELECT seul sur validations et audit
    FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
        IF has_table_privilege('authenticated', 'public.courriers_dossiers_campagnes', v_priv) THEN
            RAISE EXCEPTION 'Privilege interdit (%) pour authenticated sur courriers_dossiers_campagnes', v_priv;
        END IF;
    END LOOP;

    IF NOT has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'SELECT')
       OR NOT has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'INSERT')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'UPDATE')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'DELETE')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'TRUNCATE')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'REFERENCES')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'TRIGGER')
       OR has_table_privilege('authenticated', 'public.courriers_fiscaux_pme', 'MAINTAIN') THEN
        RAISE EXCEPTION 'Privileges invalides pour authenticated sur courriers_fiscaux_pme';
    END IF;

    FOREACH v_tbl_short IN ARRAY ARRAY['validations_fiscales_pme', 'audit_journal_immuable'] LOOP
        v_tbl := 'public.' || v_tbl_short;
        IF NOT has_table_privilege('authenticated', v_tbl, 'SELECT')
           OR has_table_privilege('authenticated', v_tbl, 'INSERT')
           OR has_table_privilege('authenticated', v_tbl, 'UPDATE')
           OR has_table_privilege('authenticated', v_tbl, 'DELETE')
           OR has_table_privilege('authenticated', v_tbl, 'TRUNCATE')
           OR has_table_privilege('authenticated', v_tbl, 'REFERENCES')
           OR has_table_privilege('authenticated', v_tbl, 'TRIGGER')
           OR has_table_privilege('authenticated', v_tbl, 'MAINTAIN') THEN
            RAISE EXCEPTION 'Privileges invalides pour authenticated sur %', v_tbl;
        END IF;
    END LOOP;

    -- service_role : SELECT/INSERT/UPDATE/DELETE sur 3 tables ; SELECT/INSERT seul sur audit_journal_immuable
    FOREACH v_tbl_short IN ARRAY ARRAY['courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme'] LOOP
        v_tbl := 'public.' || v_tbl_short;
        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
            IF NOT has_table_privilege('service_role', v_tbl, v_priv)
               OR has_table_privilege('service_role', v_tbl, v_priv || ' WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege DML invalide (%) pour service_role sur %', v_priv, v_tbl;
            END IF;
        END LOOP;
        FOREACH v_priv IN ARRAY ARRAY['TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('service_role', v_tbl, v_priv) THEN
                RAISE EXCEPTION 'Privilege excessif (%) pour service_role sur %', v_priv, v_tbl;
            END IF;
        END LOOP;
    END LOOP;

    IF NOT has_table_privilege('service_role', 'public.audit_journal_immuable', 'SELECT')
       OR NOT has_table_privilege('service_role', 'public.audit_journal_immuable', 'INSERT')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'UPDATE')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'DELETE')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'TRUNCATE')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'REFERENCES')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'TRIGGER')
       OR has_table_privilege('service_role', 'public.audit_journal_immuable', 'MAINTAIN') THEN
        RAISE EXCEPTION 'Privileges invalides pour service_role sur audit_journal_immuable';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.table_privileges
         WHERE table_schema = 'public'
           AND table_name IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable')
           AND grantee IN ('PUBLIC', 'anon')
    ) OR EXISTS (
        SELECT 1 FROM information_schema.column_privileges
         WHERE table_schema = 'public'
           AND table_name IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable')
           AND grantee IN ('PUBLIC', 'anon')
    ) THEN
        RAISE EXCEPTION 'Privilege table ou colonne inattendu pour PUBLIC/anon';
    END IF;

    -- Controle exhaustif des privileges colonnes pour authenticated et service_role
    FOR v_col IN
        SELECT table_name, column_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable')
    LOOP
        v_tbl := 'public.' || v_col.table_name;

        -- authenticated
        IF v_col.table_name = 'courriers_dossiers_campagnes' THEN
            FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES'] LOOP
                IF has_column_privilege('authenticated', v_tbl, v_col.column_name, v_priv) THEN
                    RAISE EXCEPTION 'Privilege colonne interdit (%) pour authenticated sur %.%', v_priv, v_tbl, v_col.column_name;
                END IF;
            END LOOP;
        ELSIF v_col.table_name = 'courriers_fiscaux_pme' THEN
            IF NOT has_column_privilege('authenticated', v_tbl, v_col.column_name, 'SELECT')
               OR NOT has_column_privilege('authenticated', v_tbl, v_col.column_name, 'INSERT')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'UPDATE')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'REFERENCES')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'SELECT WITH GRANT OPTION')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'INSERT WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege colonne invalide pour authenticated sur %.%', v_tbl, v_col.column_name;
            END IF;
        ELSE
            IF NOT has_column_privilege('authenticated', v_tbl, v_col.column_name, 'SELECT')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'INSERT')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'UPDATE')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'REFERENCES')
               OR has_column_privilege('authenticated', v_tbl, v_col.column_name, 'SELECT WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege colonne invalide pour authenticated sur %.%', v_tbl, v_col.column_name;
            END IF;
        END IF;

        -- service_role
        IF v_col.table_name = 'audit_journal_immuable' THEN
            IF NOT has_column_privilege('service_role', v_tbl, v_col.column_name, 'SELECT')
               OR NOT has_column_privilege('service_role', v_tbl, v_col.column_name, 'INSERT')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'UPDATE')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'REFERENCES')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'SELECT WITH GRANT OPTION')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'INSERT WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege colonne invalide pour service_role sur %.%', v_tbl, v_col.column_name;
            END IF;
        ELSE
            IF NOT has_column_privilege('service_role', v_tbl, v_col.column_name, 'SELECT')
               OR NOT has_column_privilege('service_role', v_tbl, v_col.column_name, 'INSERT')
               OR NOT has_column_privilege('service_role', v_tbl, v_col.column_name, 'UPDATE')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'REFERENCES')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'SELECT WITH GRANT OPTION')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'INSERT WITH GRANT OPTION')
               OR has_column_privilege('service_role', v_tbl, v_col.column_name, 'UPDATE WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege colonne invalide pour service_role sur %.%', v_tbl, v_col.column_name;
            END IF;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM information_schema.column_privileges
         WHERE table_schema = 'public'
           AND table_name IN ('courriers_dossiers_campagnes', 'courriers_fiscaux_pme', 'validations_fiscales_pme', 'audit_journal_immuable')
           AND grantee IN ('authenticated', 'service_role')
           AND is_grantable = 'YES'
    ) THEN
        RAISE EXCEPTION 'WITH GRANT OPTION colonne interdit detecte';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles u ON u.oid = m.member
       WHERE u.rolname IN ('anon', 'authenticated', 'service_role')
    ) THEN
        RAISE EXCEPTION 'Appartenance sortante interdite detectee';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.roleid
        JOIN pg_roles mem ON mem.oid = m.member
       WHERE r.rolname IN ('anon', 'authenticated', 'service_role')
         AND mem.rolname NOT IN ('authenticator', 'postgres', 'supabase_realtime_admin')
    ) THEN
        RAISE EXCEPTION 'Appartenance entrante inattendue detectee';
    END IF;
END
$$;

COMMIT;
