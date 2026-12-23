-- Migration additive G4 : Durcissement et persistance durable de public.comptables_growth
-- A EXECUTER UNIQUEMENT APRES APPROBATION HUMAINE (NE PAS APPLIQUER AUTOMATIQUEMENT)

ALTER TABLE public.comptables_growth
    ADD COLUMN IF NOT EXISTS pme_phones JSONB DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS telephone_normalise TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS updated_at TEXT DEFAULT '';

CREATE UNIQUE INDEX IF NOT EXISTS idx_comptables_growth_tel_norm_unique
    ON public.comptables_growth (telephone_normalise)
    WHERE telephone_normalise IS NOT NULL AND telephone_normalise <> '';

ALTER TABLE public.comptables_growth ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.comptables_growth FROM anon, authenticated;
