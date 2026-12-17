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
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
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

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = "Control another phone"
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        frame = FrameLayout(this)
        web = WebView(this)
        frame.addView(web, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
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
        else if (server != null) web.loadUrl(server + path()) else askServer()
    }

    private fun askServer() {
        val input = EditText(this).apply { hint = "https://your-hostlink.onrender.com" }
        AlertDialog.Builder(this).setTitle("HOSTLINK website address").setView(input).setCancelable(false)
            .setPositiveButton("Open") { _, _ ->
                var u = input.text.toString().trim().trimEnd('/')
                if (u.isEmpty()) { finish(); return@setPositiveButton }
                if (!u.startsWith("http")) u = "https://$u"
                getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_URL, u).apply()
                web.loadUrl(u + path())
            }
            .setNegativeButton("Cancel") { _, _ -> finish() }.show()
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

    override fun onDestroy() { web.destroy(); super.onDestroy() }

    companion object {
        private const val PREFS = "controller"
        private const val KEY_URL = "url"
        const val EXTRA_PATH = "path"

        /** The server this phone is paired with, else the address typed last time. */
        fun serverUrl(ctx: Context): String? =
            (ctx.applicationContext as HostLinkApp).prefs.serverUrl?.trimEnd('/')
                ?: ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_URL, null)
    }
}
