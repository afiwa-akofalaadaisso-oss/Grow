BEGIN;

-- ============================================================================
-- Migration Supabase — Phase B : Persistance Conformité DGID & Sécurité RLS
-- Fichier : chat_grow/supabase_migration_phase_b_conformite_rls.sql
-- À exécuter dans Supabase -> SQL Editor (ne pas exécuter automatiquement)
-- ============================================================================
-- HYPOTHÈSES DE SÉCURITÉ & DÉPENDANCES BACKEND :
-- 1. Le backend FastAPI (GROWTH) utilise la clé serveur `service_role`
--    (qui possède l'attribut PostgreSQL BYPASSRLS) après vérification stricte
--    de la session PME (cookie HttpOnly / X-Growth-Token + pin_epoch) ou de la
--    session Créateur/AUTOENGINE (X-Creator-Key).
-- 2. Aucun client navigateur ne doit jamais posséder `service_role`.
-- 3. Le rôle `anon` est intégralement bloqué (REVOKE + aucune policy permissive).
-- 4. Pour le rôle `authenticated` (si utilisé via Supabase JWT), l'isolation
--    repose exclusivement sur `(auth.jwt() -> 'app_metadata' ->> 'entreprise_id')::uuid`
--    comparé à la colonne `entreprise_id`, JAMAIS sur un numéro `phone` fourni par le client.
-- 5. DÉPENDANCE BACKEND OBLIGATOIRE avant mise en production :
--    `chat_grow/main.py` doit être mis à jour pour résoudre `entreprise_id`
--    côté serveur et effectuer la double écriture/lecture vers ces 4 tables.
-- ============================================================================

-- ============================================================================
-- 1. TABLE : courriers_dossiers_campagnes (Dossiers internes AUTOENGINE)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.courriers_dossiers_campagnes (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    periode TEXT NOT NULL,
    annee INTEGER NOT NULL CHECK (annee >= 2000 AND annee <= 2100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_courriers_dossiers_annee
    ON public.courriers_dossiers_campagnes (annee, created_at DESC);

-- ============================================================================
-- 2. TABLE : courriers_fiscaux_pme (Échanges bidirectionnels AUTOENGINE <-> PME)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.courriers_fiscaux_pme (
    id TEXT PRIMARY KEY,
    entreprise_id UUID REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    dossier_id TEXT REFERENCES public.courriers_dossiers_campagnes(id) ON DELETE SET NULL,
    phone TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('TO_PME', 'FROM_PME')),
    titre TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    file_url TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    dossier_nom TEXT NOT NULL DEFAULT '',
    periode TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_entreprise_date
    ON public.courriers_fiscaux_pme (entreprise_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_phone_date
    ON public.courriers_fiscaux_pme (phone, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_courriers_fiscaux_dossier
    ON public.courriers_fiscaux_pme (dossier_nom, direction);

-- ============================================================================
-- 3. TABLE : validations_fiscales_pme (Workflow PROPOSE -> EN_ATTENTE -> APPROUVE)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.validations_fiscales_pme (
    entreprise_id UUID REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    phone TEXT NOT NULL,
    annee INTEGER NOT NULL CHECK (annee >= 2000 AND annee <= 2100),
    statut TEXT NOT NULL CHECK (statut IN ('PROPOSE', 'EN_ATTENTE', 'APPROUVE')),
    valide_par TEXT NOT NULL DEFAULT '',
    commentaire TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (phone, annee)
);

CREATE INDEX IF NOT EXISTS idx_validations_fiscales_entreprise
    ON public.validations_fiscales_pme (entreprise_id, annee);

-- ============================================================================
-- 4. TABLE : audit_journal_immuable (Journal d'audit append-only - Loi art. 37)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.audit_journal_immuable (
    id TEXT PRIMARY KEY,
    entreprise_id UUID REFERENCES public.entreprises(id) ON DELETE RESTRICT,
    phone TEXT NOT NULL,
    exercice INTEGER NOT NULL CHECK (exercice >= 0 AND exercice <= 2100),
    utilisateur TEXT NOT NULL,
    action TEXT NOT NULL,
    entite TEXT NOT NULL,
    valeur_avant TEXT NOT NULL DEFAULT '',
    valeur_apres TEXT NOT NULL DEFAULT '',
    regle_code TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_journal_entreprise_date
    ON public.audit_journal_immuable (entreprise_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_journal_phone_date
    ON public.audit_journal_immuable (phone, created_at DESC);

-- Immutabilité stricte au niveau PostgreSQL (aucune modification ni suppression ordinaire)
CREATE OR REPLACE FUNCTION public.prevent_audit_journal_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_journal_immuable est strictement append-only (modification et suppression interdites).';
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_journal_immutable ON public.audit_journal_immuable;
CREATE TRIGGER trg_audit_journal_immutable
    BEFORE UPDATE OR DELETE ON public.audit_journal_immuable
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_audit_journal_mutation();

-- ============================================================================
-- 5. SÉCURITÉ RLS & DROITS D'ACCÈS (DENY BY DEFAULT)
-- ============================================================================
ALTER TABLE public.courriers_dossiers_campagnes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.courriers_dossiers_campagnes FORCE ROW LEVEL SECURITY;

ALTER TABLE public.courriers_fiscaux_pme ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.courriers_fiscaux_pme FORCE ROW LEVEL SECURITY;

ALTER TABLE public.validations_fiscales_pme ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.validations_fiscales_pme FORCE ROW LEVEL SECURITY;

ALTER TABLE public.audit_journal_immuable ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_journal_immuable FORCE ROW LEVEL SECURITY;

-- Révocation explicite de tous droits pour `anon` sur les 4 tables
REVOKE ALL ON TABLE public.courriers_dossiers_campagnes FROM anon, authenticated;
REVOKE ALL ON TABLE public.courriers_fiscaux_pme FROM anon;
REVOKE ALL ON TABLE public.validations_fiscales_pme FROM anon;
REVOKE ALL ON TABLE public.audit_journal_immuable FROM anon;

-- Révocation explicite de UPDATE/DELETE/TRUNCATE sur le journal d'audit
REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_journal_immuable FROM PUBLIC, anon, authenticated;

-- Droits limités pour `authenticated` (gouvernés strictement par les policies RLS ci-dessous)
GRANT SELECT, INSERT ON TABLE public.courriers_fiscaux_pme TO authenticated;
GRANT SELECT ON TABLE public.validations_fiscales_pme TO authenticated;
GRANT SELECT ON TABLE public.audit_journal_immuable TO authenticated;

-- Policies `courriers_dossiers_campagnes` : strictement réservée au backend/AUTOENGINE (`service_role`),
-- aucune policy pour `anon` ni `authenticated` -> refus total par défaut.
DROP POLICY IF EXISTS deny_all_campagnes_auth ON public.courriers_dossiers_campagnes;

-- Policies `courriers_fiscaux_pme` : isolation stricte par `entreprise_id` issu des claims serveur `app_metadata`
DROP POLICY IF EXISTS pme_select_own_courriers ON public.courriers_fiscaux_pme;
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

DROP POLICY IF EXISTS pme_insert_own_courriers ON public.courriers_fiscaux_pme;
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

-- Policies `validations_fiscales_pme` : lecture seule de ses propres validations (jamais d'écriture client)
DROP POLICY IF EXISTS pme_select_own_validations ON public.validations_fiscales_pme;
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

-- Policies `audit_journal_immuable` : lecture seule de ses propres traces (écriture réservée au backend `service_role`)
DROP POLICY IF EXISTS pme_select_own_audit ON public.audit_journal_immuable;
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

COMMIT;
