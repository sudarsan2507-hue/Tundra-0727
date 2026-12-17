package com.hostlink.client.ui

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.format.DateFormat
import android.widget.EditText
import android.widget.TextView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.Toast
import com.google.zxing.integration.android.IntentIntegrator
import com.hostlink.client.BuildConfig
import com.hostlink.client.accessibility.HostLinkAccessibilityService
import com.hostlink.client.app.AppUpdater
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Prefs
import com.hostlink.client.networking.HlpClient
import com.hostlink.client.networking.PairingClient
import com.hostlink.client.services.HostLinkService
import com.hostlink.client.services.ReconnectWorker
import kotlin.concurrent.thread

/**
 * Owner's control panel: pairing, connection status, permission management, the active
 * session with an always-visible "End session" button, and the local access history.
 */
class MainActivity : Activity() {
    private val app get() = application as HostLinkApp
    private lateinit var root: LinearLayout
    private val refresh: () -> Unit = { runOnUiThread { render() } }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        root = Ui.column(this).apply { setBackgroundColor(0xFFF3F4F6.toInt()) }
        setContentView(ScrollView(this).apply { addView(root) })
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF)
        }
    }

    override fun onResume() {
        super.onResume()
        HostLinkService.listeners += refresh
        app.accessLog.addListener(refresh)
        if (app.prefs.isPaired && app.prefs.connectEnabled && HostLinkService.current == null) HostLinkService.start(this)
        render()
        if (intent?.getBooleanExtra(EXTRA_CHECK_UPDATE, false) == true) { intent.removeExtra(EXTRA_CHECK_UPDATE); checkForUpdate(manual = true) }
        else if (System.currentTimeMillis() - lastUpdateCheck > 30 * 60_000L) checkForUpdate(manual = false)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
    }

    // ------------------------------------------------------------------ in-app update

    private var updateDialogOpen = false

    private fun checkForUpdate(manual: Boolean) {
        if (updateDialogOpen) return
        lastUpdateCheck = System.currentTimeMillis()
        thread(name = "update-check") {
            val info = AppUpdater.checkNewer()
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                when {
                    info != null -> askToUpdate(info)
                    manual -> Toast.makeText(this, "You have the latest version (v${BuildConfig.VERSION_NAME})", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    private fun askToUpdate(info: AppUpdater.Info) {
        updateDialogOpen = true
        AlertDialog.Builder(this)
            .setTitle("Update available")
            .setMessage("HOSTLINK Client v${info.name} is ready (you have v${BuildConfig.VERSION_NAME}). Update now?")
            .setPositiveButton("Update") { _, _ -> downloadAndInstall(info) }
            .setNegativeButton("Later", null)
            .setOnDismissListener { updateDialogOpen = false }
            .show()
    }

    private fun downloadAndInstall(info: AppUpdater.Info) {
        val label = TextView(this).apply { setPadding(Ui.dp(context, 24), Ui.dp(context, 16), Ui.dp(context, 24), 0); text = "Starting download…" }
        val dlg = AlertDialog.Builder(this).setTitle("Downloading update").setView(label).setCancelable(false).show()
        thread(name = "update-download") {
            try {
                val apk = AppUpdater.download(this, info) { pct ->
                    runOnUiThread { label.text = if (pct >= 0) "Downloading… $pct%" else "Downloading…" }
                }
                runOnUiThread {
                    dlg.dismiss()
                    if (!AppUpdater.install(this, apk)) {
                        Toast.makeText(this, "Allow HOSTLINK to install apps, then come back and tap Update again", Toast.LENGTH_LONG).show()
                        lastUpdateCheck = 0
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    dlg.dismiss()
                    Toast.makeText(this, "Update failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onPause() {
        HostLinkService.listeners -= refresh
        app.accessLog.removeListener(refresh)
        super.onPause()
    }

    private fun render() {
        root.removeAllViews()
        root.addView(Ui.title(this, "HOSTLINK Client", 24f))
        root.addView(Ui.text(this, "Remote assistance for your own device · v${BuildConfig.VERSION_NAME}", Ui.MUTED, 12f))
        renderSession()
        renderSetup()
        renderControl()
        renderConnection()
        root.addView(Ui.button(this, if (showMore) "Hide settings" else "More settings", Ui.MUTED) { showMore = !showMore; render() })
        if (showMore) {
            root.addView(Ui.button(this, "Check for updates", Ui.MUTED) { checkForUpdate(manual = true) })
            renderPermissions()
            renderHistory()
        }
    }

    private var showMore = false

    // ------------------------------------------------------------------ 3-step setup
    private fun notifOk() = Build.VERSION.SDK_INT < 33 ||
        checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
    private fun batteryOk() = getSystemService(PowerManager::class.java)!!.isIgnoringBatteryOptimizations(packageName)

    private fun renderSetup() {
        val paired = app.prefs.isPaired
        val control = HostLinkAccessibilityService.isEnabled(this)
        val ready = notifOk() && batteryOk()
        val c = Ui.card(this)
        if (paired && control && ready) {
            c.addView(Ui.text(this, "✓ All set", Ui.OK, 20f))
            c.addView(Ui.text(this, "When someone connects, tap ALLOW, then “Start now”."))
            root.addView(c); return
        }
        c.addView(Ui.title(this, "Setup: 3 steps"))
        fun step(n: Int, done: Boolean, label: String) =
            c.addView(Ui.text(this, (if (done) "✓  " else "$n.  ") + label, if (done) Ui.OK else 0xFF111827.toInt(), 17f))

        step(1, paired, "Connect")
        if (!paired) {
            c.addView(Ui.button(this, "Scan QR code") { scanQr() })
            c.addView(Ui.button(this, "Type code instead", Ui.MUTED) { manualPair() })
        }

        step(2, control, "Allow remote control")
        if (!control) {
            c.addView(Ui.text(this, "Tap the button, then tap HOSTLINK → turn it on → Allow.", Ui.MUTED, 13f))
            c.addView(Ui.button(this, "Turn on remote control") { openAccessibility() })
            if (Build.VERSION.SDK_INT >= 33) {
                c.addView(Ui.text(this, "Switch is grey? Tap “App info” → ⋮ (top right) → “Allow restricted settings”, then try again.", Ui.MUTED, 12f))
                c.addView(Ui.button(this, "App info", Ui.MUTED) {
                    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
                })
            }
        }

        step(3, ready, "Keep it ready")
        if (!ready) c.addView(Ui.button(this, "Allow") { askReady() })
        root.addView(c)
    }

    /** Opens HOSTLINK's own accessibility page where Android allows it, else the list. */
    private fun openAccessibility() {
        val me = android.content.ComponentName(this, HostLinkAccessibilityService::class.java).flattenToString()
        val direct = Intent("android.settings.ACCESSIBILITY_DETAILS_SETTINGS").putExtra(Intent.EXTRA_COMPONENT_NAME, me)
        runCatching { startActivity(direct) }.onFailure { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
    }

    /** Notifications first (Android 13+), then battery: one button for both. */
    private fun askReady() {
        if (!notifOk()) { requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF); return }
        if (!batteryOk()) {
            @Suppress("BatteryLife")
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_NOTIF && notifOk() && app.prefs.isPaired && !batteryOk()) askReady() // go on to battery
        render()
    }

    // ------------------------------------------------------------------ session
    private fun renderSession() {
        val svc = HostLinkService.current ?: return
        svc.pendingRequest?.let { req ->
            val c = Ui.card(this)
            c.addView(Ui.title(this, "Session request"))
            c.addView(Ui.text(this, "${req.requestedBy} wants: ${req.capabilities.joinToString { Prefs.LABELS[it] ?: it }}"))
            c.addView(Ui.button(this, "Review request") { startActivity(Intent(this, SessionRequestActivity::class.java)) })
            root.addView(c)
        }
        svc.session?.let { s ->
            val c = Ui.card(this)
            c.addView(Ui.title(this, "● Remote session active").apply { setTextColor(Ui.DANGER) })
            c.addView(Ui.text(this, "Host user: ${s.requestedBy}"))
            c.addView(Ui.text(this, "Started: ${DateFormat.getTimeFormat(this).format(s.startedAt)}"))
            c.addView(Ui.text(this, "Allowed: ${s.granted.filterValues { it }.keys.joinToString { Prefs.LABELS[it] ?: it }.ifBlank { "nothing" }}"))
            c.addView(Ui.button(this, "END SESSION NOW", Ui.DANGER) { svc.endSession("ended by device owner", notifyHost = true) })
            root.addView(c)
        }
    }

    // ------------------------------------------------------------------ app to app control
    private fun renderControl() {
        val c = Ui.card(this)
        c.addView(Ui.title(this, "Control a laptop or phone"))
        c.addView(Ui.text(this, "See and control your laptop or another phone that has HOSTLINK. Its owner must accept first.", Ui.MUTED, 12f))
        c.addView(Ui.button(this, "Open controller") { startActivity(Intent(this, ControllerActivity::class.java)) })
        c.addView(Ui.text(this, "New phone? Show a QR here and scan it with the other phone's HOSTLINK app.", Ui.MUTED, 12f))
        c.addView(Ui.button(this, "Add a phone (show QR)", Ui.MUTED) {
            startActivity(Intent(this, ControllerActivity::class.java).putExtra(ControllerActivity.EXTRA_PATH, "/pair"))
        })
        root.addView(c)
    }

    // ------------------------------------------------------------------ connection & pairing
    private fun renderConnection() {
        val p = app.prefs
        val c = Ui.card(this)
        c.addView(Ui.title(this, "Host connection"))
        if (!p.isPaired) return // step 1 of the setup card handles pairing
        val svc = HostLinkService.current
        val state = svc?.connectionState ?: HlpClient.State.DISCONNECTED
        val color = when (state) { HlpClient.State.CONNECTED -> Ui.OK; HlpClient.State.REVOKED, HlpClient.State.AUTH_FAILED -> Ui.DANGER; else -> Ui.WARN }
        c.addView(Ui.text(this, "● ${state.name.lowercase().replace('_', ' ')}", color, 16f))
        svc?.connectionDetail?.takeIf { it.isNotBlank() }?.let { c.addView(Ui.text(this, it, Ui.MUTED, 12f)) }
        c.addView(Ui.text(this, "Server: ${p.serverUrl}"))
        c.addView(Ui.text(this, "Device: ${p.deviceName} (${p.deviceId?.take(8)})", Ui.MUTED, 12f))
        if (svc == null || !p.connectEnabled) {
            c.addView(Ui.button(this, "Connect") {
                p.connectEnabled = true; ReconnectWorker.schedule(this); HostLinkService.start(this); render()
            })
        } else {
            c.addView(Ui.button(this, "Disconnect", Ui.WARN) {
                ReconnectWorker.cancel(this); svc.disconnect(); render()
            })
        }
        if (state == HlpClient.State.REVOKED) c.addView(Ui.text(this, "The host revoked this device. Unpair and pair again.", Ui.DANGER))
        c.addView(Ui.button(this, "Unpair this device", Ui.DANGER) { confirmUnpair() })
        root.addView(c)
    }

    private fun scanQr() {
        IntentIntegrator(this).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            .setPrompt("Scan the HOSTLINK pairing QR").setBeepEnabled(false).setOrientationLocked(false).initiateScan()
    }

    private fun manualPair() {
        val input = EditText(this).apply { hint = "{\"hostlink\":1,\"server\":\"https://…\",\"token\":\"…\"}" }
        AlertDialog.Builder(this).setTitle("Pairing code").setView(input)
            .setPositiveButton("Pair") { _, _ -> pair(input.text.toString()) }
            .setNegativeButton("Cancel", null).show()
    }

    @Deprecated("platform Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val r = IntentIntegrator.parseActivityResult(requestCode, resultCode, data)
        if (r != null) { r.contents?.let { pair(it) }; return }
        @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
    }

    private fun pair(code: String) {
        val qr = try { PairingClient.parseQr(code) } catch (e: Exception) { toast(e.message ?: "invalid code"); return }
        AlertDialog.Builder(this).setTitle("Pair with this host?")
            .setMessage("${qr.server}\n\nThe host will be able to REQUEST remote sessions. Nothing is shared until you accept a request on this phone.")
            .setPositiveButton("Pair") { _, _ ->
                toast("Pairing…")
                thread {
                    try {
                        val creds = PairingClient.register(qr, app.prefs.deviceName, BuildConfig.VERSION_NAME)
                        app.secureStore.putSecret(HostLinkService.SECRET_NAME, creds.secret)
                        app.prefs.serverUrl = qr.server
                        app.prefs.wsUrl = creds.wsUrl
                        app.prefs.deviceId = creds.deviceId
                        app.prefs.connectEnabled = true
                        app.accessLog.add("device.paired", qr.server)
                        runOnUiThread {
                            ReconnectWorker.schedule(this); HostLinkService.start(this); toast("Paired"); render()
                        }
                    } catch (e: Exception) {
                        runOnUiThread { toast(e.message ?: "pairing failed") }
                    }
                }
            }.setNegativeButton("Cancel", null).show()
    }

    private fun confirmUnpair() {
        AlertDialog.Builder(this).setTitle("Unpair?")
            .setMessage("Deletes this phone's credentials. Also revoke it on the host dashboard.")
            .setPositiveButton("Unpair") { _, _ ->
                HostLinkService.current?.disconnect()
                ReconnectWorker.cancel(this)
                app.secureStore.remove(HostLinkService.SECRET_NAME)
                app.prefs.clearPairing()
                app.accessLog.add("device.unpaired", "")
                render()
            }.setNegativeButton("Cancel", null).show()
    }

    // ------------------------------------------------------------------ permissions
    private fun renderPermissions() {
        val c = Ui.card(this)
        c.addView(Ui.title(this, "What the host may request"))
        c.addView(Ui.text(this, "You still approve every session; these are the upper limits.", Ui.MUTED, 12f))
        Prefs.CAPABILITIES.forEach { cap ->
            c.addView(Switch(this).apply {
                text = Prefs.LABELS[cap]; isChecked = app.prefs.allowed(cap); textSize = 15f
                setPadding(0, Ui.dp(context, 6), 0, Ui.dp(context, 6))
                setOnCheckedChangeListener { _, v -> app.prefs.setAllowed(cap, v); app.accessLog.add("permission.changed", "$cap=$v") }
            })
        }
        app.prefs.trustedHosts.forEach { who ->
            c.addView(Ui.text(this, "Always allowed: $who", Ui.MUTED))
            c.addView(Ui.button(this, "Ask me again for $who", Ui.MUTED) {
                app.prefs.trustedHosts = app.prefs.trustedHosts - who; app.accessLog.add("trust.removed", who); render()
            })
        }
        c.addView(Ui.title(this, "Android permissions", 16f))
        val a11y = HostLinkAccessibilityService.isEnabled(this)
        c.addView(Ui.text(this, "Accessibility service (remote control): ${if (a11y) "ON" else "off"}", if (a11y) Ui.OK else Ui.MUTED))
        c.addView(Ui.button(this, "Open Accessibility settings", Ui.MUTED) { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) })
        val pm = getSystemService(PowerManager::class.java)!!
        val unrestricted = pm.isIgnoringBatteryOptimizations(packageName)
        c.addView(Ui.text(this, "Unrestricted battery (reliable reconnects): ${if (unrestricted) "yes" else "no"}", if (unrestricted) Ui.OK else Ui.MUTED))
        if (!unrestricted) c.addView(Ui.button(this, "Allow background reconnection", Ui.MUTED) {
            @Suppress("BatteryLife")
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
        })
        if (Build.VERSION.SDK_INT >= 33) {
            val notif = checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
            c.addView(Ui.text(this, "Notifications (session requests): ${if (notif) "allowed" else "blocked"}", if (notif) Ui.OK else Ui.DANGER))
            if (!notif) c.addView(Ui.button(this, "Allow notifications", Ui.MUTED) { requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF) })
        }
        if (Build.VERSION.SDK_INT >= 26) {
            val install = packageManager.canRequestPackageInstalls()
            c.addView(Ui.text(this, "Install apps sent by host: ${if (install) "allowed" else "not allowed"}", Ui.MUTED))
            c.addView(Ui.button(this, "Install-unknown-apps setting", Ui.MUTED) {
                startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
            })
        }
        root.addView(c)
    }

    // ------------------------------------------------------------------ history
    private fun renderHistory() {
        val c = Ui.card(this)
        c.addView(Ui.title(this, "Access history"))
        val entries = app.accessLog.entries().take(60)
        if (entries.isEmpty()) c.addView(Ui.text(this, "Nothing yet.", Ui.MUTED))
        entries.forEach { e ->
            val time = DateFormat.format("MMM d HH:mm:ss", e.ts)
            c.addView(Ui.text(this, "$time  ${e.event}${if (e.detail.isNotBlank()) " — ${e.detail}" else ""}", 0xFF374151.toInt(), 12f))
        }
        root.addView(c)
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()

    companion object {
        private const val REQ_NOTIF = 10
        const val EXTRA_CHECK_UPDATE = "check_update"
        private var lastUpdateCheck = 0L
    }
}
