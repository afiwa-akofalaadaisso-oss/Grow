-- LOT 6 STAGING HARDENED (growth-staging / yadwnvxkccgjtkicdfcn)
-- Objectif :
--   1. P0-01 : Activer RLS + FORCE RLS sur public.transactions, revoquer anon/PUBLIC,
--              limiter authenticated a SELECT isole par entreprise_id (JWT app_metadata).
--   2. P1-01 : Activer RLS + FORCE RLS et restreindre les privileges sur les tables
--              Lots 1, 3, 4 et wave_abo_* (service_role sans TRUNCATE/REFERENCES/TRIGGER/MAINTAIN).
--   3. P1-02 : Creer la RPC public.delete_transaction_maintenance_atomic(text, uuid).
--   4. P1-03 : Creer la table public.etats_structurels avec RLS + FORCE RLS.
--   5. P1-04 : Creer les buckets prives GROWTH ('pieces-privees', 'courriers-prives').
--   6. Controles bloquants catalogue PostgreSQL 17 en fin de transaction.
-- Zero DROP destructif, zero dependance WhatsApp, zero modification des Lots 1 a 5.

BEGIN;

-- ============================================================================
-- 1. P1-03 : TABLE public.etats_structurels (12e besoin applicatif actif)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.etats_structurels (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entreprise_id            uuid NOT NULL REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    periode_mois             text NOT NULL,
    valeur_stock_fcfa        bigint NOT NULL DEFAULT 0 CHECK (valeur_stock_fcfa >= 0),
    immobilisations_fcfa     bigint NOT NULL DEFAULT 0 CHECK (immobilisations_fcfa >= 0),
    dettes_fournisseurs_fcfa bigint NOT NULL DEFAULT 0 CHECK (dettes_fournisseurs_fcfa >= 0),
    creances_clients_fcfa    bigint NOT NULL DEFAULT 0 CHECK (creances_clients_fcfa >= 0),
    updated_at               timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_etats_structurels_ent_mois UNIQUE (entreprise_id, periode_mois)
);

CREATE INDEX IF NOT EXISTS idx_etats_structurels_ent_mois
    ON public.etats_structurels (entreprise_id, periode_mois);

-- ============================================================================
-- 2. P1-02 : RPC public.delete_transaction_maintenance_atomic(text, uuid)
--    Contrat database.py:1915 : ne retourne non-NULL que si suppression sure
--    ou deja absente ; leve une exception sur argument invalide, mismatch
--    proprietaire ou presence de preuve numerique rattachee.
-- ============================================================================
CREATE OR REPLACE FUNCTION public.delete_transaction_maintenance_atomic(
    p_tx_id text,
    p_entreprise_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_owner uuid;
    v_has_proof boolean;
BEGIN
    IF p_tx_id IS NULL OR btrim(p_tx_id) = '' OR p_entreprise_id IS NULL THEN
        RAISE EXCEPTION 'INVALID_ARGS: p_tx_id et p_entreprise_id obligatoires';
    END IF;

    SELECT entreprise_id
      INTO v_owner
      FROM public.transactions
     WHERE id = p_tx_id
     FOR UPDATE;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'NOT_FOUND', 'id', p_tx_id);
    END IF;

    IF v_owner IS DISTINCT FROM p_entreprise_id THEN
        RAISE EXCEPTION 'OWNER_MISMATCH: transaction % appartient a une autre entreprise', p_tx_id;
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM public.preuves_numeriques WHERE transaction_id = p_tx_id
    ) INTO v_has_proof;

    IF v_has_proof THEN
        RAISE EXCEPTION 'BLOCKED_HAS_PROOF: preuve numerique rattachee a la transaction %', p_tx_id;
    END IF;

    DELETE FROM public.transactions
     WHERE id = p_tx_id AND entreprise_id = p_entreprise_id;

    RETURN jsonb_build_object('status', 'DELETED', 'id', p_tx_id);
END;
$$;

REVOKE ALL ON FUNCTION public.delete_transaction_maintenance_atomic(text, uuid)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.delete_transaction_maintenance_atomic(text, uuid)
    TO service_role;

-- ============================================================================
-- 3. P0-01 & P1-01 : RLS ENABLE + FORCE & PRIVILEGES MINIMAUX (HORS LOT 5)
-- ============================================================================
DO $$
DECLARE
    v_tbl text;
    v_col record;
    v_all_tables text[] := ARRAY[
        'entreprises',
        'transactions',
        'dettes_creances',
        'preuves_numeriques',
        'etats_structurels',
        'comptables_growth',
        'pme_comptes_identite',
        'agences_partenaires',
        'ai_feedback',
        'growth_chat_feedback',
        'growth_learned_examples',
        'abonnements_growth_remote',
        'wave_abo_applied_refs',
        'wave_abo_reconciliation_queue'
    ];
BEGIN
    FOREACH v_tbl IN ARRAY v_all_tables LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', v_tbl);
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', v_tbl);
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM PUBLIC, anon, authenticated, service_role', v_tbl);
    END LOOP;

    -- Revocation explicite des privileges residuels au niveau des colonnes
    FOR v_col IN
        SELECT table_name, column_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = ANY(v_all_tables)
    LOOP
        EXECUTE format(
            'REVOKE ALL (%I) ON TABLE public.%I FROM PUBLIC, anon, authenticated, service_role',
            v_col.column_name, v_col.table_name
        );
    END LOOP;

    -- service_role : DML uniquement (aucun TRUNCATE/REFERENCES/TRIGGER/MAINTAIN)
    FOREACH v_tbl IN ARRAY v_all_tables LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO service_role', v_tbl);
    END LOOP;
END
$$;

-- authenticated : lecture seule strictement isolee sur les 5 tables PME metier.
-- Aucun INSERT/UPDATE/DELETE direct accorde a authenticated (ecritures backend uniquement).
GRANT SELECT ON TABLE
    public.entreprises,
    public.transactions,
    public.dettes_creances,
    public.preuves_numeriques,
    public.etats_structurels
TO authenticated;

-- ============================================================================
-- 4. POLICIES RLS D'ISOLATION MULTI-TENANT (IDEMPOTENTES SANS DROP)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'entreprises' AND policyname = 'pme_select_own_entreprise'
    ) THEN
        CREATE POLICY pme_select_own_entreprise
            ON public.entreprises
            FOR SELECT
            TO authenticated
            USING (
                id IS NOT NULL
                AND id = CASE
                    WHEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'transactions' AND policyname = 'pme_select_own_transactions'
    ) THEN
        CREATE POLICY pme_select_own_transactions
            ON public.transactions
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'dettes_creances' AND policyname = 'pme_select_own_dettes_creances'
    ) THEN
        CREATE POLICY pme_select_own_dettes_creances
            ON public.dettes_creances
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'preuves_numeriques' AND policyname = 'pme_select_own_preuves'
    ) THEN
        CREATE POLICY pme_select_own_preuves
            ON public.preuves_numeriques
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public' AND tablename = 'etats_structurels' AND policyname = 'pme_select_own_etats_structurels'
    ) THEN
        CREATE POLICY pme_select_own_etats_structurels
            ON public.etats_structurels
            FOR SELECT
            TO authenticated
            USING (
                entreprise_id IS NOT NULL
                AND entreprise_id = CASE
                    WHEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN ((auth.jwt() -> 'app_metadata') ->> 'entreprise_id')::uuid
                    ELSE NULL::uuid
                END
            );
    END IF;
END
$$;

-- ============================================================================
-- 5. P1-04 : BUCKETS PRIVES GROWTH ('pieces-privees', 'courriers-prives')
--    Conformement a main.py (_PIECES_BUCKET_NAME, _COURRIER_BUCKET_NAME)
-- ============================================================================
INSERT INTO storage.buckets (id, name, public)
SELECT 'pieces-privees', 'pieces-privees', false
WHERE NOT EXISTS (SELECT 1 FROM storage.buckets WHERE id = 'pieces-privees');

INSERT INTO storage.buckets (id, name, public)
SELECT 'courriers-prives', 'courriers-prives', false
WHERE NOT EXISTS (SELECT 1 FROM storage.buckets WHERE id = 'courriers-prives');

-- ============================================================================
-- 6. CONTROLES BLOQUANTS CATALOGUE POSTGRESQL 17
-- ============================================================================
DO $$
DECLARE
    v_tbl text;
    v_priv text;
    v_cnt integer;
    v_all_tables text[] := ARRAY[
        'entreprises', 'transactions', 'dettes_creances', 'preuves_numeriques',
        'etats_structurels', 'comptables_growth', 'pme_comptes_identite',
        'agences_partenaires', 'ai_feedback', 'growth_chat_feedback',
        'growth_learned_examples', 'abonnements_growth_remote',
        'wave_abo_applied_refs', 'wave_abo_reconciliation_queue'
    ];
    v_backend_only text[] := ARRAY[
        'comptables_growth', 'pme_comptes_identite', 'agences_partenaires',
        'ai_feedback', 'growth_chat_feedback', 'growth_learned_examples',
        'abonnements_growth_remote', 'wave_abo_applied_refs',
        'wave_abo_reconciliation_queue'
    ];
    v_pme_select text[] := ARRAY[
        'entreprises', 'transactions', 'dettes_creances',
        'preuves_numeriques', 'etats_structurels'
    ];
BEGIN
    -- 6.1 etats_structurels : 8 colonnes, index et contraintes valides
    SELECT count(*) INTO v_cnt
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'etats_structurels';
    IF v_cnt <> 8 THEN
        RAISE EXCEPTION 'public.etats_structurels: 8 colonnes attendues, % trouvees', v_cnt;
    END IF;

    -- 6.2 RLS + FORCE + privileges anon/service_role sur les 14 tables
    FOREACH v_tbl IN ARRAY v_all_tables LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = v_tbl
               AND c.relrowsecurity AND c.relforcerowsecurity
        ) THEN
            RAISE EXCEPTION 'RLS/FORCE manquant sur public.%', v_tbl;
        END IF;

        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('anon', 'public.' || v_tbl, v_priv) THEN
                RAISE EXCEPTION 'Privilege interdit (%) pour anon sur public.%', v_priv, v_tbl;
            END IF;
        END LOOP;

        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
            IF NOT has_table_privilege('service_role', 'public.' || v_tbl, v_priv)
               OR has_table_privilege('service_role', 'public.' || v_tbl, v_priv || ' WITH GRANT OPTION') THEN
                RAISE EXCEPTION 'Privilege DML invalide (%) pour service_role sur public.%', v_priv, v_tbl;
            END IF;
        END LOOP;

        FOREACH v_priv IN ARRAY ARRAY['TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('service_role', 'public.' || v_tbl, v_priv) THEN
                RAISE EXCEPTION 'Privilege excessif (%) pour service_role sur public.%', v_priv, v_tbl;
            END IF;
        END LOOP;
    END LOOP;

    -- 6.3 authenticated : aucun droit sur tables backend-only ; SELECT seul sur 5 tables PME
    FOREACH v_tbl IN ARRAY v_backend_only LOOP
        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('authenticated', 'public.' || v_tbl, v_priv) THEN
                RAISE EXCEPTION 'Privilege interdit (%) pour authenticated sur table backend-only public.%', v_priv, v_tbl;
            END IF;
        END LOOP;
    END LOOP;

    FOREACH v_tbl IN ARRAY v_pme_select LOOP
        IF NOT has_table_privilege('authenticated', 'public.' || v_tbl, 'SELECT')
           OR has_table_privilege('authenticated', 'public.' || v_tbl, 'SELECT WITH GRANT OPTION') THEN
            RAISE EXCEPTION 'Privilege SELECT invalide pour authenticated sur public.%', v_tbl;
        END IF;
        FOREACH v_priv IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER', 'MAINTAIN'] LOOP
            IF has_table_privilege('authenticated', 'public.' || v_tbl, v_priv) THEN
                RAISE EXCEPTION 'Privilege ecriture interdit (%) pour authenticated sur public.%', v_priv, v_tbl;
            END IF;
        END LOOP;
    END LOOP;

    -- 6.4 Aucun privilege PUBLIC/anon dans information_schema
    IF EXISTS (
        SELECT 1 FROM information_schema.table_privileges
         WHERE table_schema = 'public' AND table_name = ANY(v_all_tables)
           AND grantee IN ('PUBLIC', 'anon')
    ) THEN
        RAISE EXCEPTION 'Privilege table inattendu pour PUBLIC/anon';
    END IF;

    -- 6.5 RPC delete_transaction_maintenance_atomic : SECURITY DEFINER + search_path + EXECUTE service_role seul
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public' AND p.proname = 'delete_transaction_maintenance_atomic'
           AND p.prosecdef = true
           AND coalesce(p.proconfig, ARRAY[]::text[]) @> ARRAY['search_path=pg_catalog, public']
    ) THEN
        RAISE EXCEPTION 'RPC delete_transaction_maintenance_atomic absente ou mal configuree';
    END IF;

    IF has_function_privilege('public', 'public.delete_transaction_maintenance_atomic(text, uuid)', 'EXECUTE')
       OR has_function_privilege('anon', 'public.delete_transaction_maintenance_atomic(text, uuid)', 'EXECUTE')
       OR has_function_privilege('authenticated', 'public.delete_transaction_maintenance_atomic(text, uuid)', 'EXECUTE')
       OR NOT has_function_privilege('service_role', 'public.delete_transaction_maintenance_atomic(text, uuid)', 'EXECUTE') THEN
        RAISE EXCEPTION 'Permissions EXECUTE invalides sur delete_transaction_maintenance_atomic';
    END IF;

    -- 6.6 Buckets prives GROWTH
    IF NOT EXISTS (SELECT 1 FROM storage.buckets WHERE id = 'pieces-privees' AND public = false)
       OR NOT EXISTS (SELECT 1 FROM storage.buckets WHERE id = 'courriers-prives' AND public = false) THEN
        RAISE EXCEPTION 'Buckets prives pieces-privees ou courriers-prives absents ou publics';
    END IF;
END
$$;

COMMIT;
