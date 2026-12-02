package com.hostlink.client.services

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Log

/** Restores the connection after a reboot or app update, if the owner left it enabled. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val app = context.applicationContext as HostLinkApp
        if (!app.prefs.isPaired || !app.prefs.connectEnabled) return
        try {
            // BOOT_COMPLETED is an Android-documented exemption for starting a foreground service
            // (the specialUse type is allowed from boot on Android 15).
            HostLinkService.start(context)
            app.accessLog.add("connection.autostart", intent.action ?: "")
        } catch (e: Exception) {
            Log.w("boot", "could not start service from ${intent.action}", e)
            ReconnectWorker.schedule(context)
        }
    }
}
