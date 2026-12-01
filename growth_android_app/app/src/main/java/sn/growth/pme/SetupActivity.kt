package sn.growth.pme

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

class SetupActivity : AppCompatActivity() {

    private lateinit var inputPhone: EditText
    private lateinit var txtNotifStatus: TextView
    private lateinit var txtBatteryStatus: TextView
    private lateinit var txtRecentLogs: TextView
    private lateinit var btnGrantNotif: Button
    private lateinit var btnGrantBattery: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)

        inputPhone = findViewById(R.id.inputPhone)
        txtNotifStatus = findViewById(R.id.txtNotifStatus)
        txtBatteryStatus = findViewById(R.id.txtBatteryStatus)
        txtRecentLogs = findViewById(R.id.txtRecentLogs)
        btnGrantNotif = findViewById(R.id.btnGrantNotif)
        btnGrantBattery = findViewById(R.id.btnGrantBattery)

        val btnSaveAndOpen = findViewById<Button>(R.id.btnSaveAndOpen)
        val btnTestConnection = findViewById<Button>(R.id.btnTestConnection)

        val savedPhone = GrowthPrefs.getPhone(this)
        if (savedPhone.isNotEmpty()) {
            inputPhone.setText(savedPhone)
        } else {
            // Lien reçu sur WhatsApp : le numéro est pré-rempli, le commerçant n'a qu'à confirmer
            val linkPhone = intent?.data?.getQueryParameter("phone")
            if (!linkPhone.isNullOrBlank()) {
                inputPhone.setText(GrowthPrefs.normalizeSenegalPhone(linkPhone))
            }
        }

        // Demander la permission POST_NOTIFICATIONS sur Android 13+ pour le service discret
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1001)
            }
        }

        btnGrantNotif.setOnClickListener {
            savePhoneIfTyped()
            AlertDialog.Builder(this)
                .setTitle("Lecture de vos notifications")
                .setMessage(
                    "Growth PME lit uniquement les notifications de paiement de Wave, Wave Business, " +
                        "Orange Money / Max it et Mixx (montant, nom de l'expéditeur, référence).\n\n" +
                        "Ces informations sont envoyées à votre compte Growth pour enregistrer automatiquement " +
                        "vos ventes et dépenses dans votre comptabilité.\n\n" +
                        "Vos autres notifications et vos messages privés ne sont jamais lus ni envoyés. " +
                        "Vous pouvez retirer cet accès à tout moment dans les paramètres Android."
                )
                .setPositiveButton("J'accepte") { _, _ ->
                    Toast.makeText(
                        this,
                        "Activez « Growth — Relais Wave & Orange Money » puis revenez ici",
                        Toast.LENGTH_LONG
                    ).show()
                    try {
                        startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                    } catch (_: Exception) {
                        startActivity(Intent(Settings.ACTION_SETTINGS))
                    }
                }
                .setNegativeButton("Refuser", null)
                .show()
        }

        btnGrantBattery.setOnClickListener {
            savePhoneIfTyped()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                try {
                    val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                        data = Uri.parse("package:$packageName")
                    }
                    startActivity(intent)
                } catch (_: Exception) {
                    try {
                        startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                    } catch (_: Exception) {
                    }
                }
            }
        }

        btnTestConnection.setOnClickListener {
            val clean = savePhoneIfTyped()
            if (clean.length < 9) {
                Toast.makeText(this, "Entrez d'abord votre numéro WhatsApp", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            btnTestConnection.isEnabled = false
            btnTestConnection.text = "Test en cours..."
            RelayUploader.sendHeartbeatAsync(this) { ok, msg ->
                runOnUiThread {
                    btnTestConnection.isEnabled = true
                    btnTestConnection.text = "Tester la connexion avec Growth"
                    Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                    refreshStatusUi()
                }
            }
        }

        btnSaveAndOpen.setOnClickListener {
            val clean = savePhoneIfTyped()
            if (clean.length < 9) {
                Toast.makeText(this, "Entrez un numéro WhatsApp valide (ex: 78 877 38 27)", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            if (RelayUploader.isNotificationAccessEnabled(this)) {
                try {
                    RelayForegroundService.start(this)
                } catch (_: Exception) {
                }
                RelayUploader.sendHeartbeatAsync(this)
            }
            val intent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(intent)
            finish()
        }
    }

    override fun onResume() {
        super.onResume()
        refreshStatusUi()
        if (GrowthPrefs.getPhone(this).isNotEmpty() && RelayUploader.isNotificationAccessEnabled(this)) {
            try {
                RelayForegroundService.start(this)
            } catch (_: Exception) {
            }
            RelayUploader.sendHeartbeatAsync(this)
        }
    }

    private fun savePhoneIfTyped(): String {
        val raw = inputPhone.text?.toString()?.trim().orEmpty()
        if (raw.isEmpty()) return GrowthPrefs.getPhone(this)
        return GrowthPrefs.setPhone(this, raw)
    }

    private fun refreshStatusUi() {
        val notifOk = RelayUploader.isNotificationAccessEnabled(this)
        val batteryOk = RelayUploader.isBatteryOptimizationIgnored(this)
        val pending = GrowthPrefs.getOfflineCount(this)

        if (notifOk) {
            txtNotifStatus.text = "Accès notifications : Activé"
            txtNotifStatus.setTextColor(ContextCompat.getColor(this, R.color.growth_mint))
            btnGrantNotif.text = "Actif"
        } else {
            txtNotifStatus.text = "Accès notifications : À activer"
            txtNotifStatus.setTextColor(ContextCompat.getColor(this, R.color.growth_warn))
            btnGrantNotif.text = "Autoriser"
        }

        if (batteryOk) {
            txtBatteryStatus.text = "Arrière-plan 24h/24 : Activé"
            txtBatteryStatus.setTextColor(ContextCompat.getColor(this, R.color.growth_mint))
            btnGrantBattery.text = "Actif"
        } else {
            txtBatteryStatus.text = "Arrière-plan 24h/24 : Recommandé"
            txtBatteryStatus.setTextColor(ContextCompat.getColor(this, R.color.growth_text_muted))
            btnGrantBattery.text = "Activer"
        }

        val logs = GrowthPrefs.getLogsText(this)
        txtRecentLogs.text = if (pending > 0) {
            "File d'attente hors-ligne : $pending opération(s)\n$logs"
        } else {
            logs
        }
    }
}
