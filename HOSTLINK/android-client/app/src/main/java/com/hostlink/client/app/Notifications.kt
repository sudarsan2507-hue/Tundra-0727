package com.hostlink.client.app

import android.app.Notification
import android.content.Context
import android.os.Build
import com.hostlink.client.R

object Notifications {
    const val ID_CONNECTION = 1
    const val ID_SESSION_REQUEST = 2
    const val ID_SESSION_ACTIVE = 3
    const val ID_SCREEN_CONSENT = 4
    const val ID_FILE_BASE = 1000
    const val ID_RECONNECT = 5
    const val ID_UPDATE = 6

    fun builder(context: Context, channel: String): Notification.Builder {
        val b = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(context, channel)
        else @Suppress("DEPRECATION") Notification.Builder(context)
        return b.setSmallIcon(R.drawable.ic_stat_hostlink)
    }
}
