package sn.growth.pme

import android.content.Context
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

object RelayUploader {
    private val ioExecutor = Executors.newSingleThreadExecutor()

    fun isNotificationAccessEnabled(context: Context): Boolean {
        val enabled = Settings.Secure.getString(context.contentResolver, "enabled_notification_listeners") ?: return false
        return enabled.contains(context.packageName)
    }

    fun isBatteryOptimizationIgnored(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return true
        val pm = context.getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return true
        return pm.isIgnoringBatteryOptimizations(context.packageName)
    }

    fun sendNotificationAsync(
        context: Context,
        appName: String,
        pkg: String,
        title: String,
        text: String
    ) {
        val appCtx = context.applicationContext
        val phone = GrowthPrefs.getPhone(appCtx)
        if (phone.isEmpty()) {
            GrowthPrefs.appendLog(appCtx, "Ignoré ($appName) : numéro non configuré")
            return
        }

        val payload = JSONObject()
            .put("appName", appName)
            .put("package", pkg)
            .put("title", title)
            .put("text", text)
            .put("phone", phone)
            .put("source", "growth_android_app")
            .put("timestamp", System.currentTimeMillis())
            .toString()

        ioExecutor.execute {
            val ok = postJsonSync(
                "${BuildConfig.GROWTH_BASE_URL.trimEnd('/')}/webhook/sms-relay?phone=${URLEncoder.encode(phone, "UTF-8")}",
                payload
            )
            if (ok) {
                val preview = text.replace("\n", " ").take(42)
                GrowthPrefs.appendLog(appCtx, "OK $appName : $preview")
            } else {
                GrowthPrefs.enqueueOffline(appCtx, payload)
                GrowthPrefs.appendLog(appCtx, "Hors-ligne ($appName) : mis en file d'attente")
                scheduleOfflineFlush(appCtx)
            }
        }
    }

    fun sendHeartbeatAsync(context: Context, onResult: ((Boolean, String) -> Unit)? = null) {
        val appCtx = context.applicationContext
        val phone = GrowthPrefs.getPhone(appCtx)
        if (phone.isEmpty()) {
            onResult?.invoke(false, "Numéro WhatsApp manquant")
            return
        }
        val payload = JSONObject()
            .put("phone", phone)
            .put("notification_access", isNotificationAccessEnabled(appCtx))
            .put("battery_exempt", isBatteryOptimizationIgnored(appCtx))
            .put("app_version", BuildConfig.VERSION_NAME)
            .put("device_model", "${Build.MANUFACTURER} ${Build.MODEL}")
            .toString()

        ioExecutor.execute {
            val ok = postJsonSync(
                "${BuildConfig.GROWTH_BASE_URL.trimEnd('/')}/api/app/heartbeat",
                payload
            )
            if (ok) {
                GrowthPrefs.appendLog(appCtx, "Connexion serveur Growth confirmée")
                onResult?.invoke(true, "Connecté au serveur Growth")
            } else {
                GrowthPrefs.appendLog(appCtx, "Serveur injoignable (vérifiez Internet)")
                onResult?.invoke(false, "Serveur injoignable")
            }
        }
    }

    fun postJsonSync(urlString: String, jsonBody: String): Boolean {
        var conn: HttpURLConnection? = null
        return try {
            val url = URL(urlString)
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 12_000
                readTimeout = 15_000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                setRequestProperty("User-Agent", "GrowthPME-Android/${BuildConfig.VERSION_NAME}")
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                writer.write(jsonBody)
                writer.flush()
            }
            val code = conn.responseCode
            code in 200..299
        } catch (_: Exception) {
            false
        } finally {
            conn?.disconnect()
        }
    }

    fun scheduleOfflineFlush(context: Context) {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val req = OneTimeWorkRequestBuilder<OfflineFlushWorker>()
            .setConstraints(constraints)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniqueWork("growth_offline_flush", ExistingWorkPolicy.REPLACE, req)
    }
}
