package sn.growth.pme

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import java.util.Locale

/**
 * Capteur natif Growth PME (remplace 100% MacroDroid).
 * Écoute uniquement les notifications financières :
 * - Wave & Wave Business
 * - Orange Money / Max it / Orange Business
 * - Mixx / Free Money
 * - SMS opérateurs contenant une transaction mobile money (jamais les messages privés)
 */
class GrowthNotificationListenerService : NotificationListenerService() {

    private val directFinancePackages = mapOf(
        "com.wave.business" to "Wave Business",
        "com.wave.personal" to "Wave",
        "com.orange.orangemoney" to "Orange Money",
        "com.orange.maxit" to "Max it",
        "com.orange.sn.maxit" to "Max it",
        "com.orange.myorange.osn" to "Max it",
        "com.orange.om" to "Orange Money",
        "sn.orange.marchand" to "Orange Business",
        "com.orange.business" to "Orange Business",
        "sn.free.freemoney" to "Free Money",
        "com.yas.mixx" to "Mixx by Yas",
        "sn.yas.mixx" to "Mixx by Yas",
        "com.tigo.tigosn" to "Free Money"
    )

    private val smsPackages = setOf(
        "com.google.android.apps.messaging",
        "com.samsung.android.messaging",
        "com.android.mms",
        "com.android.messaging",
        "com.xiaomi.mms",
        "com.transsion.messaging",
        "com.tecno.messaging",
        "com.infinix.messaging"
    )

    override fun onListenerConnected() {
        super.onListenerConnected()
        GrowthPrefs.appendLog(applicationContext, "Capteur natif connecté")
        RelayUploader.sendHeartbeatAsync(applicationContext)
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        if (sbn == null) return
        val pkg = sbn.packageName ?: return
        if (pkg == packageName) return

        val notif = sbn.notification ?: return
        // Ignorer les résumés de groupe et notifications persistantes système
        if ((notif.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return
        if ((notif.flags and Notification.FLAG_ONGOING_EVENT) != 0) return

        val extras = notif.extras ?: return
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()?.trim().orEmpty()
        val bigText = extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()?.trim().orEmpty()
        val normalText = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()?.trim().orEmpty()
        val body = if (bigText.isNotEmpty()) bigText else normalText

        val combined = "$title $body".trim()
        if (combined.length < 8) return

        val appLabel = resolveFinancialSource(pkg, title, body) ?: return

        // Vérifier qu'il y a bien un montant ou mot-clé transactionnel (évite les pubs promos)
        if (!looksLikeTransaction(combined)) return

        val fingerprint = "$pkg|$title|$body"
        if (GrowthPrefs.isDuplicateAndRemember(applicationContext, fingerprint)) return

        RelayUploader.sendNotificationAsync(
            context = applicationContext,
            appName = appLabel,
            pkg = pkg,
            title = title,
            text = body
        )
    }

    private fun resolveFinancialSource(pkg: String, title: String, body: String): String? {
        val pkgLow = pkg.lowercase(Locale.ROOT)
        directFinancePackages[pkgLow]?.let { return it }

        // Détection résiliente par nom de package opérateur
        if (pkgLow.contains("wave") && pkgLow.contains("business")) return "Wave Business"
        if (pkgLow.contains("wave")) return "Wave"
        if (pkgLow.contains("maxit") || pkgLow.contains("orangemoney") || pkgLow.contains("myorange")) return "Orange Money"
        if (pkgLow.contains("freemoney") || pkgLow.contains("mixx")) return "Mixx / Free Money"

        // SMS opérateurs uniquement (strictement filtré sur expéditeur/contenu opérateur)
        val isSmsApp = smsPackages.contains(pkgLow) || pkgLow.contains("messaging") || pkgLow.contains(".mms")
        if (isSmsApp) {
            val hay = "$title $body".lowercase(Locale.ROOT)
            return when {
                hay.contains("wave business") -> "Wave Business"
                hay.contains("wave") -> "Wave"
                hay.contains("orange money") || hay.contains("max it") || hay.contains("orangemoney") -> "Orange Money"
                hay.contains("free money") || hay.contains("mixx") -> "Mixx / Free Money"
                else -> null
            }
        }
        return null
    }

    private fun looksLikeTransaction(text: String): Boolean {
        val low = text.lowercase(Locale.ROOT)
        val hasDigit = Regex("\\d").containsMatchIn(low)
        if (!hasDigit) return false

        val hasCurrencyOrKeyword =
            low.contains("fcfa") ||
                low.contains("cfa") ||
                low.contains("xof") ||
                Regex("\\d\\s*f\\b").containsMatchIn(low) ||
                low.contains("reçu") ||
                low.contains("recu") ||
                low.contains("envoy") ||
                low.contains("paiement") ||
                low.contains("transfert") ||
                low.contains("payé") ||
                low.contains("paye") ||
                low.contains("retrait") ||
                low.contains("dépôt") ||
                low.contains("depot") ||
                low.contains("solde") ||
                low.contains("marchand")
        return hasCurrencyOrKeyword
    }
}
