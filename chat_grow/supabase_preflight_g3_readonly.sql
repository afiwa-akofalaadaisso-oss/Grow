-- Script SQL de préflight G3 (LECTURE SEULE uniquement — NE PAS MODIFIER LES DONNÉES)
-- À exécuter manuellement dans Supabase SQL Editor avant tout déploiement G1/G2/G4-B.

-- 1. Vérifier les tables attendues et l'état RLS
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('comptables_growth', 'entreprises', 'transactions', 'preuves_numeriques', 'courriers_fiscaux_pme')
ORDER BY c.relname;

-- 2. Vérifier les colonnes réelles de public.comptables_growth
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'comptables_growth'
ORDER BY ordinal_position;

-- 3. Vérifier les politiques RLS actives sur comptables_growth
SELECT policyname, roles, cmd
FROM pg_policies
WHERE schemaname = 'public' AND tablename = 'comptables_growth';

-- 4. Détecter d'éventuels doublons d'email normalisé dans comptables_growth
SELECT lower(trim(email)) AS email_norm, COUNT(*) AS nb
FROM public.comptables_growth
GROUP BY lower(trim(email))
HAVING COUNT(*) > 1;

-- 5. Détecter d'éventuels doublons de téléphone (avant création de l'index unique G4)
SELECT regexp_replace(coalesce(telephone, ''), '\D', '', 'g') AS tel_digits, COUNT(*) AS nb
FROM public.comptables_growth
WHERE regexp_replace(coalesce(telephone, ''), '\D', '', 'g') <> ''
GROUP BY regexp_replace(coalesce(telephone, ''), '\D', '', 'g')
HAVING COUNT(*) > 1;

-- 6. Vérifier l'existence et la visibilité des buckets privés
SELECT id, name, public
FROM storage.buckets
WHERE name IN ('preuves', 'courriers-prives', 'pieces-privees')
ORDER BY name;
