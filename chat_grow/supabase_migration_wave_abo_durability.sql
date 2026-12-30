-- Migration additive Mission 7-NONIES : Durabilité, Idempotence Illimitée & Fencing Atomique Wave Abonnement
-- À EXÉCUTER UNIQUEMENT SUR SUPABASE APRÈS VALIDATION HUMAINE EXPLICITE (NE PAS APPLIQUER AUTOMATIQUEMENT).

-- 1. Table distante illimitée des références Wave Abonnement (remplace la limite JSON à 50 entrées)
CREATE TABLE IF NOT EXISTS public.wave_abo_applied_refs (
    tx_ref TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    montant_fcfa NUMERIC(14, 2) NOT NULL CHECK (montant_fcfa >= 2500),
    plan_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'EN_COURS' CHECK (status IN ('EN_COURS', 'ECHEC_TRANSITOIRE', 'ACTIF')),
    worker_token TEXT,
    lease_expires_at TIMESTAMPTZ,
    activation_done INTEGER NOT NULL DEFAULT 0,
    financial_done INTEGER NOT NULL DEFAULT 0,
    applied_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_wave_abo_applied_refs_phone
    ON public.wave_abo_applied_refs (phone, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_wave_abo_applied_refs_status_lease
    ON public.wave_abo_applied_refs (status, lease_expires_at);

-- 2. Registre financier distant idempotent (caisse créateur Wave Abonnement)
CREATE TABLE IF NOT EXISTS public.abonnements_growth_remote (
    id BIGSERIAL PRIMARY KEY,
    tx_ref TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    nom_entreprise TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'Starter',
    montant_fcfa NUMERIC(14, 2) NOT NULL CHECK (montant_fcfa >= 2500),
    operateur TEXT NOT NULL DEFAULT 'WAVE',
    statut TEXT NOT NULL DEFAULT 'PAYE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_abonnements_growth_remote_phone
    ON public.abonnements_growth_remote (phone, id DESC);

-- 3. File durable de réconciliation (remplace la dépendance exclusive à ONBOARDING_FILE / supabase_sync_pending)
CREATE TABLE IF NOT EXISTS public.wave_abo_reconciliation_queue (
    id BIGSERIAL PRIMARY KEY,
    tx_ref TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    montant_fcfa NUMERIC(14, 2) NOT NULL,
    plan_label TEXT NOT NULL DEFAULT 'Starter',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    next_retry_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_wave_abo_recon_pending
    ON public.wave_abo_reconciliation_queue (status, next_retry_at);

-- 4. RLS et permissions minimales (serveur uniquement via service_role)
ALTER TABLE public.wave_abo_applied_refs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.abonnements_growth_remote ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.wave_abo_reconciliation_queue ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.wave_abo_applied_refs FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.abonnements_growth_remote FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.wave_abo_reconciliation_queue FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE ON TABLE public.wave_abo_applied_refs TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.abonnements_growth_remote TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.wave_abo_reconciliation_queue TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.abonnements_growth_remote_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.wave_abo_reconciliation_queue_id_seq TO service_role;

-- 5. Normalisation canonique des téléphones sénégalais & RPC transactionnelle atomique
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.normalize_sn_phone(p_raw TEXT)
RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_digits TEXT;
BEGIN
    v_digits := pg_catalog.regexp_replace(coalesce(p_raw, ''), '\D', '', 'g');
    IF v_digits LIKE '00%' THEN
        v_digits := pg_catalog.substr(v_digits, 3);
    END IF;
    IF pg_catalog.length(v_digits) = 9 AND pg_catalog.substr(v_digits, 1, 2) IN ('70', '71', '75', '76', '77', '78', '33') THEN
        RETURN '221' || v_digits;
    END IF;
    RETURN v_digits;
END;
$$;

REVOKE ALL ON FUNCTION public.normalize_sn_phone(TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.normalize_sn_phone(TEXT) TO service_role;

CREATE OR REPLACE FUNCTION public.process_wave_abonnement_tx(
    p_tx_ref TEXT,
    p_phone TEXT,
    p_montant NUMERIC,
    p_plan_id TEXT,
    p_plan_label TEXT,
    p_plan_sec INTEGER,
    p_worker_token TEXT,
    p_lease_seconds INTEGER DEFAULT 60
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_ref RECORD;
    v_ent RECORD;
    v_donnees JSONB;
    v_now TIMESTAMPTZ := pg_catalog.now();
    v_phone TEXT;
    v_exp_curr TIMESTAMPTZ;
    v_exp_new TIMESTAMPTZ;
    v_sec_curr INTEGER;
    v_sec_new INTEGER;
    v_refs JSONB;
    v_fin RECORD;
BEGIN
    v_phone := public.normalize_sn_phone(p_phone);
    IF coalesce(pg_catalog.btrim(p_tx_ref), '') = '' OR coalesce(v_phone, '') = '' OR p_montant < 2500 THEN
        RETURN pg_catalog.jsonb_build_object('status', 'invalid_input');
    END IF;

    -- Verrouiller ou créer la ligne d'idempotence dans la même transaction ACID
    INSERT INTO public.wave_abo_applied_refs (
        tx_ref, phone, montant_fcfa, plan_id, status, worker_token, lease_expires_at, created_at, updated_at
    ) VALUES (
        p_tx_ref, v_phone, p_montant, coalesce(p_plan_id, ''), 'EN_COURS', p_worker_token,
        v_now + pg_catalog.make_interval(secs => greatest(5, coalesce(p_lease_seconds, 60))), v_now, v_now
    )
    ON CONFLICT (tx_ref) DO NOTHING;

    SELECT * INTO v_ref
    FROM public.wave_abo_applied_refs
    WHERE tx_ref = p_tx_ref
    FOR UPDATE;

    IF public.normalize_sn_phone(v_ref.phone) <> v_phone OR pg_catalog.abs(v_ref.montant_fcfa - p_montant) >= 0.01 THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'conflict_mismatch',
            'tx_ref', p_tx_ref,
            'expected_phone', v_ref.phone,
            'expected_montant', v_ref.montant_fcfa
        );
    END IF;

    IF v_ref.status = 'ACTIF' THEN
        RETURN jsonb_build_object('status', 'already_processed', 'tx_ref', p_tx_ref);
    END IF;

    IF v_ref.status = 'EN_COURS' AND v_ref.worker_token <> p_worker_token AND v_ref.lease_expires_at > v_now THEN
        RETURN jsonb_build_object('status', 'already_processing', 'tx_ref', p_tx_ref);
    END IF;

    -- Prendre/renouveler la propriété du bail atomiquement
    UPDATE public.wave_abo_applied_refs
    SET status = 'EN_COURS',
        worker_token = p_worker_token,
        lease_expires_at = v_now + make_interval(secs => greatest(5, coalesce(p_lease_seconds, 60))),
        updated_at = v_now
    WHERE tx_ref = p_tx_ref;

    -- Activation sur public.entreprises (verrouillée FOR UPDATE) — obligatoire dans la même transaction ACID
    IF coalesce(v_ref.activation_done, 0) = 0 THEN
        SELECT id, nom_entreprise, telephone_whatsapp, donnees_onboarding INTO v_ent
        FROM public.entreprises
        WHERE public.normalize_sn_phone(telephone_whatsapp) = v_phone
        ORDER BY id ASC
        LIMIT 1
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'entreprise_not_found:%', v_phone;
        END IF;

        v_donnees := coalesce(v_ent.donnees_onboarding, '{}'::jsonb);
        BEGIN
            v_exp_curr := nullif(v_donnees->>'date_expiration_abonnement', '')::timestamptz;
        EXCEPTION WHEN OTHERS THEN
            v_exp_curr := NULL;
        END;
        v_exp_new := greatest(v_now, coalesce(v_exp_curr, v_now)) + interval '30 days';
        v_sec_curr := greatest(0, coalesce((v_donnees->>'voice_seconds_remaining')::integer, 0));
        v_sec_new := v_sec_curr + greatest(0, coalesce(p_plan_sec, 0));
        v_refs := coalesce(v_donnees->'wave_tx_refs_applied', '[]'::jsonb);
        IF NOT (v_refs ? p_tx_ref) THEN
            v_refs := v_refs || jsonb_build_array(p_tx_ref);
        END IF;

        v_donnees := v_donnees || jsonb_build_object(
            'abonnement_valide', true,
            'type_abonnement', 'ABONNEMENT_MENSUEL',
            'date_paiement_abonnement', to_char(v_now AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
            'date_expiration_abonnement', to_char(v_exp_new AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
            'plan_abonnement', p_plan_label,
            'montant_abonnement', p_montant,
            'voice_seconds_remaining', v_sec_new,
            'voice_quota_total_sec', p_plan_sec,
            'last_wave_tx_ref', p_tx_ref,
            'wave_tx_refs_applied', v_refs,
            'supabase_sync_pending', false
        );

        UPDATE public.entreprises
        SET donnees_onboarding = v_donnees
        WHERE id = v_ent.id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'entreprise_update_failed:%', v_ent.id;
        END IF;
    END IF;

    -- Écriture financière idempotente dans la même transaction
    INSERT INTO public.abonnements_growth_remote (
        tx_ref, phone, nom_entreprise, plan, montant_fcfa, operateur, statut
    ) VALUES (
        p_tx_ref, v_phone, coalesce(v_ent.nom_entreprise, ''), p_plan_label, p_montant, 'WAVE', 'PAYE'
    )
    ON CONFLICT (tx_ref) DO NOTHING;

    SELECT phone, montant_fcfa, statut INTO v_fin
    FROM public.abonnements_growth_remote
    WHERE tx_ref = p_tx_ref;

    IF NOT FOUND OR public.normalize_sn_phone(v_fin.phone) <> v_phone OR pg_catalog.abs(v_fin.montant_fcfa - p_montant) >= 0.01 OR v_fin.statut <> 'PAYE' THEN
        RAISE EXCEPTION 'Incohérence financière distante pour tx_ref=%', p_tx_ref;
    END IF;

    -- Confirmation finale protégée par worker_token
    UPDATE public.wave_abo_applied_refs
    SET status = 'ACTIF',
        activation_done = 1,
        financial_done = 1,
        applied_at = v_now,
        updated_at = v_now
    WHERE tx_ref = p_tx_ref AND worker_token = p_worker_token;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost';
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'status', 'activated',
        'tx_ref', p_tx_ref,
        'phone', v_phone,
        'montant_fcfa', p_montant,
        'voice_seconds_remaining', coalesce(v_sec_new, p_plan_sec)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.process_wave_abonnement_tx(TEXT, TEXT, NUMERIC, TEXT, TEXT, INTEGER, TEXT, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.process_wave_abonnement_tx(TEXT, TEXT, NUMERIC, TEXT, TEXT, INTEGER, TEXT, INTEGER) TO service_role;

-- 6. Reprise idempotente des références historiques déjà présentes dans entreprises.donnees_onboarding
INSERT INTO public.wave_abo_applied_refs (tx_ref, phone, montant_fcfa, plan_id, status, activation_done, financial_done, applied_at)
SELECT
    ref_elem AS tx_ref,
    public.normalize_sn_phone(e.telephone_whatsapp) AS phone,
    greatest(2500, coalesce((e.donnees_onboarding->>'montant_abonnement')::numeric, 3500)) AS montant_fcfa,
    coalesce(e.donnees_onboarding->>'plan_abonnement', '') AS plan_id,
    'ACTIF' AS status,
    1,
    1,
    now()
FROM public.entreprises e,
     jsonb_array_elements_text(coalesce(e.donnees_onboarding->'wave_tx_refs_applied', '[]'::jsonb)) AS ref_elem
WHERE upper(trim(coalesce(ref_elem, ''))) NOT IN ('', 'WEB_ABONNEMENT', 'MOT_CLE_PAIEMENT')
  AND public.normalize_sn_phone(e.telephone_whatsapp) <> ''
ON CONFLICT (tx_ref) DO NOTHING;
