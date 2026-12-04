package com.hostlink.client.ui

import com.hostlink.client.streaming.wholeScreenCaptureIntent
import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.widget.CheckBox
import android.widget.ScrollView
import com.hostlink.client.accessibility.HostLinkAccessibilityService
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Prefs
import com.hostlink.client.services.HostLinkService

/**
 * Shows who is asking and what for. One big "Allow" (everything the owner permits is ticked),
 * with the ticks still there to untick. "Always allow" skips this screen next time for the same
 * person. If screen sharing is allowed, Android's own screen-share dialog follows (always).
 */
class SessionRequestActivity : Activity() {
    private val boxes = LinkedHashMap<String, CheckBox>()
    private var granted: Map<String, Boolean> = emptyMap()
    private var always: CheckBox? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val svc = HostLinkService.current
        val req = svc?.pendingRequest
        if (req == null) { finish(); return }
        val prefs = (application as HostLinkApp).prefs
        val col = Ui.column(this)
        col.addView(Ui.title(this, "${req.requestedBy} wants to connect", 22f))
        col.addView(Ui.text(this, "Tap Allow, then “Start now” on the next screen. You can stop any time from the notification."))
        req.capabilities.forEach { cap ->
            val enabledByOwner = prefs.allowed(cap)
            val needsA11y = cap == "remote_input" && !HostLinkAccessibilityService.isEnabled(this)
            val box = CheckBox(this).apply {
                text = (Prefs.LABELS[cap] ?: cap) + when {
                    !enabledByOwner -> " (disabled in your settings)"
                    needsA11y -> " (turn on the HOSTLINK accessibility service first)"
                    else -> ""
                }
                isEnabled = enabledByOwner && !needsA11y
                isChecked = isEnabled
                textSize = 15f
            }
            boxes[cap] = box
        }
        col.addView(Ui.button(this, "ALLOW", Ui.OK) { accept() }.apply { textSize = 20f; minHeight = Ui.dp(context, 64) })
        val alwaysBox = CheckBox(this).apply { text = "Always allow ${req.requestedBy} (don't ask again)"; textSize = 15f }
        always = alwaysBox
        col.addView(alwaysBox)
        col.addView(Ui.text(this, "Allowed:", Ui.MUTED, 12f))
        boxes.values.forEach { col.addView(it) }
        col.addView(Ui.button(this, "Decline", Ui.DANGER) {
            svc.rejectSession(req.sessionId, "declined by device owner"); finish()
        })
        setContentView(ScrollView(this).apply { addView(col) })
        // Trusted person: skip this screen and go straight to Android's screen-share dialog.
        if (savedInstanceState == null && prefs.isTrusted(req.requestedBy)) accept()
    }

    private fun accept() {
        val req = HostLinkService.current?.pendingRequest ?: run { finish(); return }
        val prefs = (application as HostLinkApp).prefs
        if (always?.isChecked == true) {
            prefs.trustedHosts = prefs.trustedHosts + req.requestedBy
            (application as HostLinkApp).accessLog.add("trust.added", req.requestedBy)
        }
        granted = boxes.mapValues { it.value.isChecked && it.value.isEnabled }
        if (granted["screen"] == true) {
            val mpm = getSystemService(MediaProjectionManager::class.java)!!
            @Suppress("DEPRECATION") startActivityForResult(mpm.wholeScreenCaptureIntent(), REQ_CAPTURE)
        } else {
            HostLinkService.current?.acceptSession(granted, null)
            finish()
        }
    }

    @Deprecated("platform Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQ_CAPTURE) {
            val consent = if (resultCode == RESULT_OK) data else null
            HostLinkService.current?.acceptSession(granted, consent)
            finish()
            return
        }
        @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
    }

    companion object { private const val REQ_CAPTURE = 21 }
}
