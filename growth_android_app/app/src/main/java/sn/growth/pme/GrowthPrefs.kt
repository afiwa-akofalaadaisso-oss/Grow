package sn.growth.pme

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object GrowthPrefs {
    private const val PREFS_NAME = "growth_pme_prefs"
    private const val KEY_PHONE = "merchant_phone"
    private const val KEY_LOGS = "relay_logs"
    private const val KEY_QUEUE = "offline_queue"
    private const val KEY_DEDUP = "recent_hashes"

    fun normalizeSenegalPhone(raw: String): String {
        val digits = raw.replace(Regex("[^0-9]"), "")
        if (digits.isEmpty()) return ""
        return when {
            digits.startsWith("221") && digits.length >= 12 -> digits
            digits.startsWith("00221") && digits.length >= 14 -> digits.removePrefix("00")
            digits.length == 9 && (digits.startsWith("7") || digits.startsWith("3")) -> "221$digits"
            else -> digits
        }
    }

    fun getPhone(context: Context): String {
        return context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .getString(KEY_PHONE, "") ?: ""
    }

    fun setPhone(context: Context, rawPhone: String): String {
        val clean = normalizeSenegalPhone(rawPhone)
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_PHONE, clean)
            .apply()
        return clean
    }

    fun getDashboardUrl(context: Context): String {
        val phone = getPhone(context)
        val base = BuildConfig.GROWTH_BASE_URL.trimEnd('/')
        return if (phone.isNotEmpty()) "$base/dashboard?phone=$phone&app=android" else "$base/dashboard?app=android"
    }

    @Synchronized
    fun isDuplicateAndRemember(context: Context, fingerprint: String, windowMs: Long = 60_000L): Boolean {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val arr = try {
            JSONArray(prefs.getString(KEY_DEDUP, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        val kept = JSONArray()
        var duplicate = false
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val ts = obj.optLong("ts", 0L)
            val fp = obj.optString("fp", "")
            if (now - ts <= windowMs) {
                if (fp == fingerprint) duplicate = true
                kept.put(obj)
            }
        }
        if (!duplicate) {
            kept.put(JSONObject().put("fp", fingerprint).put("ts", now))
        }
        prefs.edit().putString(KEY_DEDUP, kept.toString()).apply()
        return duplicate
    }

    @Synchronized
    fun appendLog(context: Context, line: String) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val sdf = SimpleDateFormat("HH:mm:ss", Locale.FRANCE)
        val entry = "[${sdf.format(Date())}] $line"
        val arr = try {
            JSONArray(prefs.getString(KEY_LOGS, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        val next = JSONArray()
        next.put(entry)
        val maxItems = 25
        for (i in 0 until minOf(arr.length(), maxItems - 1)) {
            next.put(arr.optString(i))
        }
        prefs.edit().putString(KEY_LOGS, next.toString()).apply()
    }

    fun getLogsText(context: Context): String {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val arr = try {
            JSONArray(prefs.getString(KEY_LOGS, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        if (arr.length() == 0) return "Aucune notification captée pour l'instant."
        val sb = StringBuilder()
        for (i in 0 until arr.length()) {
            sb.append(arr.optString(i))
            if (i < arr.length() - 1) sb.append("\n")
        }
        return sb.toString()
    }

    @Synchronized
    fun enqueueOffline(context: Context, payloadJson: String) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val arr = try {
            JSONArray(prefs.getString(KEY_QUEUE, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        if (arr.length() < 100) {
            arr.put(payloadJson)
            prefs.edit().putString(KEY_QUEUE, arr.toString()).apply()
        }
    }

    @Synchronized
    fun popAllOffline(context: Context): List<String> {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val arr = try {
            JSONArray(prefs.getString(KEY_QUEUE, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        prefs.edit().putString(KEY_QUEUE, "[]").apply()
        val list = mutableListOf<String>()
        for (i in 0 until arr.length()) {
            val s = arr.optString(i, "")
            if (s.isNotEmpty()) list.add(s)
        }
        return list
    }

    fun getOfflineCount(context: Context): Int {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val arr = try {
            JSONArray(prefs.getString(KEY_QUEUE, "[]") ?: "[]")
        } catch (_: Exception) {
            JSONArray()
        }
        return arr.length()
    }
}
