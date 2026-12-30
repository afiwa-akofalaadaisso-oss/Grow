-- PROPOSITION LOCALE UNIQUEMENT (NON APPLIQUÉE)
-- Verrouillage distribué et fencing des workers pour public.wave_abo_reconciliation_queue
-- Compatible RLS Supabase (service_role uniquement) et PostgreSQL 16/17

ALTER TABLE public.wave_abo_reconciliation_queue
    ADD COLUMN IF NOT EXISTS locked_by TEXT,
    ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS lock_token TEXT;

CREATE INDEX IF NOT EXISTS idx_wave_abo_recon_claim
    ON public.wave_abo_reconciliation_queue (status, next_retry_at, locked_until);

CREATE INDEX IF NOT EXISTS idx_wave_abo_recon_fencing
    ON public.wave_abo_reconciliation_queue (tx_ref, locked_by, lock_token);

-- 1. Revendication atomique avec fencing token unique et incrément atomique de attempts
CREATE OR REPLACE FUNCTION public.claim_wave_abo_reconciliation_tasks(
    p_worker_id TEXT,
    p_limit INTEGER DEFAULT 50,
    p_lock_seconds INTEGER DEFAULT 120
)
RETURNS SETOF public.wave_abo_reconciliation_queue
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_worker TEXT := NULLIF(BTRIM(p_worker_id), '');
BEGIN
    IF v_worker IS NULL THEN
        RAISE EXCEPTION 'p_worker_id_required';
    END IF;

    RETURN QUERY
    WITH candidates AS (
        SELECT id
        FROM public.wave_abo_reconciliation_queue
        WHERE status = 'PENDING'
          AND next_retry_at <= now()
          AND (locked_until IS NULL OR locked_until < now())
        ORDER BY id ASC
        LIMIT GREATEST(1, COALESCE(p_limit, 50))
        FOR UPDATE SKIP LOCKED
    )
    UPDATE public.wave_abo_reconciliation_queue q
    SET locked_by = v_worker,
        locked_until = now() + make_interval(secs => GREATEST(5, COALESCE(p_lock_seconds, 120))),
        lock_token = gen_random_uuid()::text,
        attempts = q.attempts + 1,
        updated_at = now()
    FROM candidates c
    WHERE q.id = c.id
    RETURNING q.*;
END;
$$;

-- 2. Renouvellement de bail pour traitements longs (vérifie worker_id + lock_token + bail non expiré)
CREATE OR REPLACE FUNCTION public.renew_wave_abo_reconciliation_lease(
    p_tx_ref TEXT,
    p_worker_id TEXT,
    p_lock_token TEXT,
    p_lock_seconds INTEGER DEFAULT 120
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_new_until TIMESTAMPTZ;
BEGIN
    UPDATE public.wave_abo_reconciliation_queue
    SET locked_until = now() + make_interval(secs => GREATEST(5, COALESCE(p_lock_seconds, 120))),
        updated_at = now()
    WHERE tx_ref = p_tx_ref
      AND status = 'PENDING'
      AND locked_by = p_worker_id
      AND lock_token = p_lock_token
      AND locked_until >= now()
    RETURNING locked_until INTO v_new_until;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'lease_lost', 'tx_ref', p_tx_ref);
    END IF;

    RETURN jsonb_build_object('status', 'renewed', 'tx_ref', p_tx_ref, 'locked_until', v_new_until);
END;
$$;

-- 3. Clôture / mise à jour atomique avec fencing et libération explicite du verrou
CREATE OR REPLACE FUNCTION public.complete_wave_abo_reconciliation_task(
    p_tx_ref TEXT,
    p_worker_id TEXT,
    p_lock_token TEXT,
    p_new_status TEXT,
    p_last_error TEXT DEFAULT NULL,
    p_next_retry_at TIMESTAMPTZ DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_status TEXT := UPPER(BTRIM(COALESCE(p_new_status, '')));
BEGIN
    IF v_status NOT IN ('PENDING', 'DONE', 'FAILED') THEN
        RAISE EXCEPTION 'invalid_reconciliation_status: %', p_new_status;
    END IF;

    UPDATE public.wave_abo_reconciliation_queue
    SET status = v_status,
        last_error = CASE WHEN v_status = 'DONE' THEN NULL ELSE p_last_error END,
        next_retry_at = COALESCE(p_next_retry_at, now()),
        locked_by = NULL,
        locked_until = NULL,
        lock_token = NULL,
        updated_at = now()
    WHERE tx_ref = p_tx_ref
      AND status = 'PENDING'
      AND locked_by = p_worker_id
      AND lock_token = p_lock_token
      AND locked_until >= now();

    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'lease_lost', 'tx_ref', p_tx_ref);
    END IF;

    RETURN jsonb_build_object('status', 'updated', 'tx_ref', p_tx_ref, 'new_status', v_status);
END;
$$;

REVOKE ALL ON FUNCTION public.claim_wave_abo_reconciliation_tasks(TEXT, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.renew_wave_abo_reconciliation_lease(TEXT, TEXT, TEXT, INTEGER) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.complete_wave_abo_reconciliation_task(TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.claim_wave_abo_reconciliation_tasks(TEXT, INTEGER, INTEGER) TO service_role;
GRANT EXECUTE ON FUNCTION public.renew_wave_abo_reconciliation_lease(TEXT, TEXT, TEXT, INTEGER) TO service_role;
GRANT EXECUTE ON FUNCTION public.complete_wave_abo_reconciliation_task(TEXT, TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ) TO service_role;
