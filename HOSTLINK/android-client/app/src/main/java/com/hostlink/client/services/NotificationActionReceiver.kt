package com.hostlink.client.services

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Handles "End session" / "Decline" taps on notifications. */
class NotificationActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val svc = HostLinkService.current ?: return
        when (intent.action) {
            HostLinkService.ACTION_END_SESSION -> svc.endSession("ended by device owner", notifyHost = true)
            HostLinkService.ACTION_REJECT -> svc.pendingRequest?.let { svc.rejectSession(it.sessionId, "declined by device owner") }
        }
    }
}
