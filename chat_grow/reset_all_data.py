import os
import glob
import sqlite3
import json
from supabase import create_client
from dotenv import load_dotenv

load_dotenv('chat_grow/.env')

test_phones = ['221788773827', '788773827', '+221788773827']

print("--- 1. NETTOYAGE SUPABASE ---")
url = os.getenv('SUPABASE_URL')
key = os.getenv('SUPABASE_KEY')
if url and key:
    sb = create_client(url, key)
    # Find enterprise
    res_ent = sb.table('entreprises').select('*').execute()
    for ent in res_ent.data:
        tel = str(ent.get('telephone_whatsapp') or '')
        ent_id = ent.get('id')
        print(f"Found entreprise: {ent_id} | {ent.get('nom_entreprise')} | {tel}")
        if any(p in tel for p in ['788773827']):
            print(f"-> Deleting transactions for {ent_id}...")
            sb.table('transactions').delete().eq('entreprise_id', ent_id).execute()
            print(f"-> Deleting dettes_creances for {ent_id}...")
            try:
                sb.table('dettes_creances').delete().eq('entreprise_id', ent_id).execute()
            except Exception as e:
                pass
            print(f"-> Deleting entreprise {ent_id}...")
            sb.table('entreprises').delete().eq('id', ent_id).execute()
            print("Entreprise and all associated rows deleted from Supabase!")

print("\n--- 2. NETTOYAGE FICHIERS JSON ---")
json_files = [
    ('chat_grow/onboarding_states.json', {}),
    ('chat_grow/fournisseurs_memoire.json', {}),
    ('chat_grow/pme_otp_registry.json', {}),
    ('chat_grow/demandes_visa_cabinet.json', []),
    ('chat_grow/backup_abonnement_tests.json', {}),
    ('backup_abonnement_tests.json', {})
]
for jf, empty_val in json_files:
    if os.path.exists(jf):
        with open(jf, 'w', encoding='utf-8') as f:
            json.dump(empty_val, f)
        print(f"Reset {jf} to {type(empty_val).__name__}.")

print("\n--- 3. NETTOYAGE SQLITE LOCAL ---")
db_files = glob.glob('*.db') + glob.glob('chat_grow/*.db')
for db in set(db_files):
    if not os.path.exists(db):
        continue
    try:
        conn = sqlite3.connect(db)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [r[0] for r in cur.fetchall()]
        print(f"Database: {db} (tables: {tables})")
        for t in tables:
            try:
                # Delete rows related to test phone or all rows if it's test tables
                for col in ['telephone_whatsapp', 'telephone', 'phone', 'entreprise_id']:
                    try:
                        cur.execute(f"DELETE FROM {t} WHERE {col} LIKE '%788773827%'")
                    except Exception:
                        pass
                if t in ['transactions', 'pieces_justificatives', 'dettes_creances', 'etats_structurels']:
                    cur.execute(f"DELETE FROM {t}")
                if t == 'entreprises':
                    cur.execute("DELETE FROM entreprises WHERE telephone_whatsapp LIKE '%788773827%'")
            except Exception as e:
                pass
        conn.commit()
        conn.close()
        print(f"Cleaned {db}")
    except Exception as e:
        print(f"Error on {db}: {e}")

print("\n--- RESET COMPLET TERMINE SANS AUCUNE TRACE ---")
