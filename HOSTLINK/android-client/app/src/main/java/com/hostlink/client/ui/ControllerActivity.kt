package com.hostlink.client.ui

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.content.pm.ActivityInfo
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.graphics.Bitmap
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import com.hostlink.client.app.HostLinkApp

/**
 * "Control another phone": opens the HOSTLINK host dashboard inside the app, so one phone can
 * view and control another paired phone (app to app). Uses the same server as this phone's
 * pairing, or a server address the user types once. Sign-in, consent and audit stay exactly as
 * on the website: the other phone's owner still has to accept every session.
 */
class ControllerActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var frame: FrameLayout
    private var fullView: View? = null
    private var fullCallback: WebChromeClient.CustomViewCallback? = null
    private lateinit var chrome: WebChromeClient

    // loading / error panel shown over the page, so a slow or failed load never looks stuck
    private lateinit var panel: LinearLayout
    private lateinit var panelTitle: TextView
    private lateinit var panelText: TextView
    private lateinit var spinner: ProgressBar
    private val main = Handler(Looper.getMainLooper())
    private var failed = false
    private var retries = 0
    private val slow = Runnable { showPanel("Still loading…", "The free server may be waking up. This can take up to 1 minute.\n\nAddress: ${serverUrl(this) ?: "-"}", busy = true) }
    private val retry = Runnable { reload() }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = "HOSTLINK controller"
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        frame = FrameLayout(this).apply { fitsSystemWindows = true } // Android 15 draws apps under the status bar otherwise
        web = WebView(this)
        frame.addView(web, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        buildPanel()
        setContentView(frame)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true // the dashboard keeps its sign-in token here
            mediaPlaybackRequiresUserGesture = false // live screen video starts without an extra tap
        }
        web.addJavascriptInterface(Bridge(), "HostLinkApp")
        val server = serverUrl(this)
        web.webViewClient = object : WebViewClient() {
            // stay inside the app for the HOSTLINK server; open anything else in the browser
            override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
                val host = req.url.host
                if (host != null && host == Uri.parse(serverUrl(this@ControllerActivity) ?: "").host) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, req.url)) }
                return true
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
                // "failed" is not reset here: WebView can report the error before this call,
                // which hid the error and left a blank "Not Found" page. reload() resets it.
                main.removeCallbacks(slow)
                main.postDelayed(slow, 8000)
            }

            override fun onPageFinished(view: WebView, url: String?) {
                main.removeCallbacks(slow)
                if (!failed) { panel.visibility = View.GONE; retries = 0 }
            }

            override fun onReceivedError(view: WebView, req: WebResourceRequest, err: WebResourceError) {
                if (!req.isForMainFrame) return
                failed = true
                main.removeCallbacks(slow)
                showPanel("Could not open the website", "${err.description}\n\nAddress: ${req.url}\n\nCheck the address is right, then tap Retry.", busy = false)
            }

            override fun onReceivedHttpError(view: WebView, req: WebResourceRequest, res: WebResourceResponse) {
                if (!req.isForMainFrame) return
                failed = true
                main.removeCallbacks(slow)
                if (res.statusCode in 502..504 && retries < 24) {
                    // Render answers 502/503 while the free server wakes up: try again by itself
                    retries++
                    showPanel("Waking up the server…", "This can take up to 1 minute. Trying again by itself (${retries})…", busy = true)
                    main.postDelayed(retry, 5000)
                } else {
                    showPanel("The website gave an error", "Error ${res.statusCode}\n\nAddress: ${req.url}", busy = false)
                }
            }
        }
        chrome = object : WebChromeClient() {
            // the dashboard's fullscreen (⛶) button
            override fun onShowCustomView(view: View, callback: CustomViewCallback) {
                fullView?.let { onHideCustomView() }
                fullView = view; fullCallback = callback
                frame.addView(view, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
                actionBar?.hide()
            }
            override fun onHideCustomView() {
                fullView?.let { frame.removeView(it) }
                fullView = null; fullCallback?.onCustomViewHidden(); fullCallback = null
                actionBar?.show()
            }
        }
        web.webChromeClient = chrome
        if (savedInstanceState != null) web.restoreState(savedInstanceState)
        else if (server != null) reload() else askServer()
    }

    private fun buildPanel() {
        panel = Ui.column(this, 24).apply { setBackgroundColor(0xFFFFFFFF.toInt()); gravity = Gravity.CENTER }
        spinner = ProgressBar(this)
        panelTitle = Ui.title(this, "Opening…").apply { gravity = Gravity.CENTER }
        panelText = Ui.text(this, "").apply { gravity = Gravity.CENTER }
        panel.addView(spinner)
        panel.addView(panelTitle)
        panel.addView(panelText)
        // one under the other: side by side, the first button took the whole width and hid the second
        panel.addView(Ui.button(this, "Retry") { retries = 0; reload() })
        panel.addView(Ui.button(this, "Change address", color = 0xFF6B7280.toInt()) { askServer() })
        frame.addView(panel, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }

    private fun showPanel(title: String, text: String, busy: Boolean) {
        panelTitle.text = title
        panelText.text = text
        spinner.visibility = if (busy) View.VISIBLE else View.GONE
        panel.visibility = View.VISIBLE
    }

    private fun reload() {
        main.removeCallbacks(retry)
        val server = serverUrl(this) ?: return askServer()
        failed = false
        showPanel("Opening…", "Address: $server", busy = true)
        web.loadUrl(server + path())
    }

    private fun askServer() {
        val input = EditText(this).apply { hint = DEFAULT_SERVER; setText(serverUrl(this@ControllerActivity) ?: DEFAULT_SERVER) }
        AlertDialog.Builder(this).setTitle("HOSTLINK website address").setView(input).setCancelable(false)
            .setPositiveButton("Open") { _, _ ->
                var u = input.text.toString().trim().trimEnd('/')
                if (u.isEmpty()) { if (serverUrl(this) == null) finish(); return@setPositiveButton }
                if (!u.startsWith("http")) u = "https://$u"
                getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_URL, u).apply()
                retries = 0
                reload()
            }
            .setNegativeButton("Cancel") { _, _ -> if (serverUrl(this) == null) finish() }.show()
    }

    /** Lets the dashboard's full view turn the phone sideways (for a laptop screen) and hide
     *  the phone's status and navigation bars. Only layout changes; nothing else is exposed. */
    inner class Bridge {
        @JavascriptInterface
        fun setLandscape(on: Boolean) = runOnUiThread {
            requestedOrientation = if (on) ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE else ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }

        @JavascriptInterface
        fun setImmersive(on: Boolean) = runOnUiThread { immersive(on) }
    }

    @Suppress("DEPRECATION")
    private fun immersive(on: Boolean) {
        window.decorView.systemUiVisibility = if (on) {
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        } else View.SYSTEM_UI_FLAG_VISIBLE
    }

    /** Which dashboard page to open first, e.g. "/pair" to show a pairing QR. */
    private fun path(): String = intent.getStringExtra(EXTRA_PATH)?.takeIf { it.startsWith("/") } ?: ""

    override fun onSaveInstanceState(outState: Bundle) { super.onSaveInstanceState(outState); web.saveState(outState) }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            fullView != null -> chrome.onHideCustomView()
            web.canGoBack() -> web.goBack()
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    override fun onDestroy() { main.removeCallbacksAndMessages(null); web.destroy(); super.onDestroy() }

    companion object {
        private const val PREFS = "controller"
        private const val KEY_URL = "url"
        const val EXTRA_PATH = "path"
        const val DEFAULT_SERVER = "https://hostlink-ailo.onrender.com"

        /** The address typed here ("Change address"), else the server this phone is paired with. */
        fun serverUrl(ctx: Context): String? =
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_URL, null)
                ?.takeUnless { "your-hostlink" in it } // the example address an older version could save
                ?: (ctx.applicationContext as HostLinkApp).prefs.serverUrl?.trimEnd('/')
                ?: DEFAULT_SERVER
    }
}
