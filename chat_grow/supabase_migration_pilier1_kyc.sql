-- Migration Supabase — Pilier 1 : Identité Juridique, Capital, KYC Gérant & Anti-Fraude
-- À exécuter dans Supabase -> SQL Editor

-- 1. Colonnes officielles d'identité fiscale, capital & KYC / Anti-Fraude sur `entreprises`
ALTER TABLE entreprises
    ADD COLUMN IF NOT EXISTS registre_commerce TEXT,
    ADD COLUMN IF NOT EXISTS forme_juridique TEXT,
    ADD COLUMN IF NOT EXISTS statut_juridique TEXT,
    ADD COLUMN IF NOT EXISTS capital_statut TEXT DEFAULT 'NON_JUSTIFIE',
    ADD COLUMN IF NOT EXISTS attestation_capital_url TEXT,
    ADD COLUMN IF NOT EXISTS attestation_capital_sha256 TEXT,
    ADD COLUMN IF NOT EXISTS gerant_nom_cni TEXT,
    ADD COLUMN IF NOT EXISTS gerant_cni_numero TEXT,
    ADD COLUMN IF NOT EXISTS gerant_kyc_statut TEXT DEFAULT 'NON_VERIFIE',
    ADD COLUMN IF NOT EXISTS gerant_cni_url TEXT,
    ADD COLUMN IF NOT EXISTS gerant_cni_sha256 TEXT,
    ADD COLUMN IF NOT EXISTS gerant_selfie_url TEXT,
    ADD COLUMN IF NOT EXISTS gerant_selfie_sha256 TEXT,
    ADD COLUMN IF NOT EXISTS fraude_statut TEXT DEFAULT 'PROPRE',
    ADD COLUMN IF NOT EXISTS fraude_alertes JSONB DEFAULT '[]'::jsonb;

-- Index anti-doublon inter-comptes (NINEA / RCCM / CNI Gérant)
CREATE INDEX IF NOT EXISTS idx_entreprises_ninea
    ON entreprises (ninea) WHERE ninea IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_entreprises_rccm
    ON entreprises (registre_commerce) WHERE registre_commerce IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_entreprises_cni
    ON entreprises (gerant_cni_numero) WHERE gerant_cni_numero IS NOT NULL;

-- 2. Enrichissement de `preuves_numeriques` (NINEA, RCCM, Attestation, CNI & Selfie WhatsApp)
ALTER TABLE preuves_numeriques
    ADD COLUMN IF NOT EXISTS entreprise_id UUID REFERENCES entreprises(id) ON DELETE CASCADE,
    ADD COLUMN IF NOT EXISTS type_piece TEXT DEFAULT 'RECU_TRANSACTION',
    ADD COLUMN IF NOT EXISTS statut_verification TEXT DEFAULT 'VALIDE',
    ADD COLUMN IF NOT EXISTS metadata_ocr JSONB DEFAULT '{}'::jsonb;

-- Autoriser les pièces d'identité/KYC non rattachées à une écriture de caisse
ALTER TABLE preuves_numeriques
    ALTER COLUMN transaction_id DROP NOT NULL;

-- Index anti-fraude sur l'empreinte SHA-256 (empêche la réutilisation d'un même fichier)
CREATE INDEX IF NOT EXISTS idx_preuves_sha256
    ON preuves_numeriques (hash_sha256) WHERE hash_sha256 IS NOT NULL;
