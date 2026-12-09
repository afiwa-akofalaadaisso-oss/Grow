-- Migration Supabase — Tables manquantes : Collecte, Modération & Mémoire Apprentissage Growth + Référentiels
-- À copier-coller et exécuter dans Supabase -> SQL Editor

-- 1. Journal des retours utilisateurs (👍 / 👎) et file de modération en attente (PENDING_REVIEW)
CREATE TABLE IF NOT EXISTS public.growth_chat_feedback (
    id TEXT PRIMARY KEY,
    phone TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT 'whatsapp_main',
    rating TEXT NOT NULL CHECK (rating IN ('UP', 'DOWN', 'CODE_TASK')),
    question TEXT DEFAULT '',
    reply TEXT DEFAULT '',
    correction TEXT DEFAULT '',
    moderation_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    reviewed_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_gcf_status_created
    ON public.growth_chat_feedback (moderation_status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_gcf_phone_created
    ON public.growth_chat_feedback (phone, created_at DESC);

-- 2. Exemples et corrections VALIDÉS par modération (injectés automatiquement dans le cerveau Growth)
CREATE TABLE IF NOT EXISTS public.growth_learned_examples (
    id TEXT PRIMARY KEY,
    phone TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'MERCHANT' CHECK (scope IN ('MERCHANT', 'GLOBAL')),
    type_exemple TEXT NOT NULL DEFAULT 'CORRECTION',
    question TEXT NOT NULL,
    resolution TEXT NOT NULL,
    tokens_json TEXT DEFAULT '[]',
    hits INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_gle_scope_created
    ON public.growth_learned_examples (scope, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_gle_phone_created
    ON public.growth_learned_examples (phone, created_at DESC);

-- 3. Experts-Comptables & Cabinets Partenaires
CREATE TABLE IF NOT EXISTS public.comptables_growth (
    id TEXT PRIMARY KEY,
    nom_complet TEXT NOT NULL,
    nom_cabinet TEXT NOT NULL,
    numero_ordre TEXT DEFAULT '',
    email TEXT UNIQUE NOT NULL,
    telephone TEXT DEFAULT '',
    mot_de_passe_hash TEXT DEFAULT '',
    statut_validation TEXT DEFAULT 'valide',
    date_inscription TEXT DEFAULT '',
    dernier_acces TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_comptables_email
    ON public.comptables_growth (email);

-- 4. Journal simple 👍 / 👎 historique WhatsApp
CREATE TABLE IF NOT EXISTS public.ai_feedback (
    id BIGSERIAL PRIMARY KEY,
    phone TEXT DEFAULT '',
    rating TEXT DEFAULT '',
    message_id TEXT DEFAULT '',
    created_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ai_feedback_phone
    ON public.ai_feedback (phone, id DESC);

-- 5. Agences partenaires Growth (réseau de proximité)
CREATE TABLE IF NOT EXISTS public.agences_partenaires (
    id BIGSERIAL PRIMARY KEY,
    nom TEXT NOT NULL,
    ville TEXT DEFAULT 'Dakar',
    quartier TEXT DEFAULT '',
    telephone TEXT DEFAULT '',
    actif BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
