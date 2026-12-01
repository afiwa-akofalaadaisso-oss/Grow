package sn.growth.pme

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var swipeRefresh: SwipeRefreshLayout
    private lateinit var progressBar: ProgressBar
    private lateinit var offlineOverlay: LinearLayout
    private lateinit var relayStatusText: TextView
    private lateinit var relayStatusDot: View

    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var lastLoadedPhone: String = ""

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = filePathCallback ?: return@registerForActivityResult
        filePathCallback = null
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            val data = result.data!!
            val clip = data.clipData
            if (clip != null && clip.itemCount > 0) {
                val uris = Array(clip.itemCount) { idx -> clip.getItemAt(idx).uri }
                callback.onReceiveValue(uris)
            } else if (data.data != null) {
                callback.onReceiveValue(arrayOf(data.data!!))
            } else {
                callback.onReceiveValue(null)
            }
        } else {
            callback.onReceiveValue(null)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Si le numéro WhatsApp n'est pas encore configuré, ouvrir directement l'écran d'activation rapide
        if (GrowthPrefs.getPhone(this).isEmpty()) {
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }

        setContentView(R.layout.activity_main)

        webView = findViewById(R.id.growthWebView)
        swipeRefresh = findViewById(R.id.swipeRefresh)
        progressBar = findViewById(R.id.webProgressBar)
        offlineOverlay = findViewById(R.id.offlineOverlay)
        relayStatusText = findViewById(R.id.relayStatusText)
        relayStatusDot = findViewById(R.id.relayStatusDot)

        val btnOpenRelay = findViewById<TextView>(R.id.btnOpenRelaySettings)
        val relayBar = findViewById<LinearLayout>(R.id.relayStatusBar)
        val btnRetry = findViewById<Button>(R.id.btnRetryWeb)

        val openSetup = {
            startActivity(Intent(this, SetupActivity::class.java))
        }
        btnOpenRelay.setOnClickListener { openSetup() }
        relayBar.setOnClickListener { openSetup() }

        btnRetry.setOnClickListener {
            offlineOverlay.visibility = View.GONE
            swipeRefresh.visibility = View.VISIBLE
            webView.reload()
        }

        swipeRefresh.setColorSchemeColors(ContextCompat.getColor(this, R.color.growth_mint))
        swipeRefresh.setProgressBackgroundColorSchemeColor(ContextCompat.getColor(this, R.color.growth_card))
        swipeRefresh.setOnRefreshListener {
            webView.reload()
        }

        configureWebView()
        loadPortal()

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    finish()
                }
            }
        })
    }

    override fun onResume() {
        super.onResume()
        updateRelayBanner()

        val currentPhone = GrowthPrefs.getPhone(this)
        if (currentPhone.isNotEmpty() && currentPhone != lastLoadedPhone) {
            loadPortal()
        }

        if (currentPhone.isNotEmpty() && RelayUploader.isNotificationAccessEnabled(this)) {
            try {
                RelayForegroundService.start(this)
            } catch (_: Exception) {
            }
            RelayUploader.scheduleOfflineFlush(this)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, true)

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            allowContentAccess = true
            useWideViewPort = true
            loadWithOverviewMode = true
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            userAgentString = "$userAgentString GrowthPME-Android/${BuildConfig.VERSION_NAME}"
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url?.toString() ?: return false
                if (url.startsWith("whatsapp://") || url.startsWith("https://wa.me/") || url.startsWith("tel:") || url.startsWith("mailto:")) {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    } catch (_: Exception) {
                    }
                    return true
                }
                return false
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                progressBar.visibility = View.VISIBLE
                offlineOverlay.visibility = View.GONE
                swipeRefresh.visibility = View.VISIBLE
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                progressBar.visibility = View.GONE
                swipeRefresh.isRefreshing = false
            }

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    progressBar.visibility = View.GONE
                    swipeRefresh.isRefreshing = false
                    swipeRefresh.visibility = View.GONE
                    offlineOverlay.visibility = View.VISIBLE
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                progressBar.progress = newProgress
                if (newProgress >= 100) progressBar.visibility = View.GONE
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                return try {
                    val intent = Intent(Intent.ACTION_GET_CONTENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "*/*"
                        putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/*", "application/pdf"))
                    }
                    fileChooserLauncher.launch(Intent.createChooser(intent, "Choisir un reçu ou un relevé"))
                    true
                } catch (_: Exception) {
                    this@MainActivity.filePathCallback = null
                    false
                }
            }
        }
    }

    private fun loadPortal() {
        lastLoadedPhone = GrowthPrefs.getPhone(this)
        val url = GrowthPrefs.getDashboardUrl(this)
        webView.loadUrl(url)
    }

    private fun updateRelayBanner() {
        val active = RelayUploader.isNotificationAccessEnabled(this)
        val pending = GrowthPrefs.getOfflineCount(this)
        if (active) {
            relayStatusDot.backgroundTintList = ContextCompat.getColorStateList(this, R.color.growth_mint)
            relayStatusText.text = if (pending > 0) {
                "Relais actif • $pending en attente"
            } else {
                "Relais Wave & OM actif"
            }
            relayStatusText.setTextColor(ContextCompat.getColor(this, R.color.growth_mint))
        } else {
            relayStatusDot.backgroundTintList = ContextCompat.getColorStateList(this, R.color.growth_warn)
            relayStatusText.text = "Activer la détection Wave & OM"
            relayStatusText.setTextColor(ContextCompat.getColor(this, R.color.growth_warn))
        }
    }
}
