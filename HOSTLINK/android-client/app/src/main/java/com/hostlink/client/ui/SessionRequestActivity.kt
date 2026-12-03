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
 * Shows who is asking and what for. The owner ticks what to allow; if screen sharing is
 * allowed, Android's own MediaProjection consent dialog follows.
 */
class SessionRequestActivity : Activity() {
    private val boxes = LinkedHashMap<String, CheckBox>()
    private var granted: Map<String, Boolean> = emptyMap()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val svc = HostLinkService.current
        val req = svc?.pendingRequest
        if (req == null) { finish(); return }
        val prefs = (application as HostLinkApp).prefs
        val col = Ui.column(this)
        col.addView(Ui.title(this, "Remote session request", 22f))
        col.addView(Ui.text(this, "${req.requestedBy} on ${prefs.serverUrl?.substringAfter("://")} is asking to connect to this phone."))
        col.addView(Ui.text(this, "Choose what to allow. You can end the session at any time from the notification.", Ui.MUTED, 12f))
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
                isChecked = isEnabled && cap != "remote_input" // remote control is opt-in each time
                textSize = 16f
            }
            boxes[cap] = box
            col.addView(box)
        }
        col.addView(Ui.button(this, "Allow selected") { accept() })
        col.addView(Ui.button(this, "Decline", Ui.DANGER) {
            svc.rejectSession(req.sessionId, "declined by device owner"); finish()
        })
        setContentView(ScrollView(this).apply { addView(col) })
    }

    private fun accept() {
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
