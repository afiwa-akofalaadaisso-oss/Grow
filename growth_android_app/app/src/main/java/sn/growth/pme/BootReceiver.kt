package sn.growth.pme

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val action = intent?.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            if (GrowthPrefs.getPhone(context).isNotEmpty() && RelayUploader.isNotificationAccessEnabled(context)) {
                try {
                    RelayForegroundService.start(context)
                    RelayUploader.scheduleOfflineFlush(context)
                } catch (_: Exception) {
                }
            }
        }
    }
}
