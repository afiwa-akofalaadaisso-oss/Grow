-- Migration Supabase : Table dédiée aux comptes PME, code PIN et identité légale (RCCM, NINEA, Attestation, CA)
-- À exécuter dans Supabase SQL Editor si la table n'existe pas encore.

CREATE TABLE IF NOT EXISTS public.pme_comptes_identite (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    telephone TEXT NOT NULL UNIQUE,
    code_pin_hash TEXT,
    nom_entreprise TEXT DEFAULT '',
    statut_juridique TEXT DEFAULT '',
    regime_fiscal TEXT DEFAULT '',
    rccm TEXT DEFAULT '',
    ninea TEXT DEFAULT '',
    attestation_url TEXT DEFAULT '',
    rccm_doc_url TEXT DEFAULT '',
    ninea_doc_url TEXT DEFAULT '',
    ca_annuel_fcfa NUMERIC DEFAULT 0,
    capital_fcfa NUMERIC DEFAULT 0,
    onboarding_termine BOOLEAN DEFAULT FALSE,
    abonnement_plan TEXT DEFAULT 'essai_7j',
    essai_expire_le TIMESTAMPTZ,
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pme_comptes_identite_telephone
    ON public.pme_comptes_identite (telephone);
