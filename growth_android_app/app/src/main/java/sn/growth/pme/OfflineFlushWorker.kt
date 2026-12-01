package sn.growth.pme

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.net.URLEncoder

class OfflineFlushWorker(
    appContext: Context,
    params: WorkerParameters
) : Worker(appContext, params) {

    override fun doWork(): Result {
        val phone = GrowthPrefs.getPhone(applicationContext)
        if (phone.isEmpty()) return Result.success()

        val queued = GrowthPrefs.popAllOffline(applicationContext)
        if (queued.isEmpty()) return Result.success()

        val url = "${BuildConfig.GROWTH_BASE_URL.trimEnd('/')}/webhook/sms-relay?phone=${URLEncoder.encode(phone, "UTF-8")}"
        val failed = mutableListOf<String>()
        var sentCount = 0

        for (payload in queued) {
            if (RelayUploader.postJsonSync(url, payload)) {
                sentCount++
            } else {
                failed.add(payload)
            }
        }

        if (sentCount > 0) {
            GrowthPrefs.appendLog(applicationContext, "Synchronisation différée : $sentCount tx envoyée(s)")
        }

        if (failed.isNotEmpty()) {
            for (p in failed) {
                GrowthPrefs.enqueueOffline(applicationContext, p)
            }
            return Result.retry()
        }
        return Result.success()
    }
}
