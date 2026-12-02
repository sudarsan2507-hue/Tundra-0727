package com.hostlink.client.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import com.hostlink.client.services.ReconnectWorker

class HostLinkApp : Application() {
    lateinit var prefs: Prefs
    lateinit var secureStore: SecureStore
    lateinit var accessLog: AccessLog

    override fun onCreate() {
        super.onCreate()
        instance = this
        prefs = Prefs(this)
        secureStore = SecureStore(this)
        accessLog = AccessLog(this)
        createChannels()
        if (prefs.isPaired && prefs.connectEnabled) ReconnectWorker.schedule(this)
    }

    private fun createChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = getSystemService(NotificationManager::class.java)!!
        nm.createNotificationChannel(NotificationChannel(CH_CONNECTION, "Host connection", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Shows that HOSTLINK is connected to your host"
        })
        nm.createNotificationChannel(NotificationChannel(CH_SESSION, "Remote sessions", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Session requests and the active-session indicator"
        })
        nm.createNotificationChannel(NotificationChannel(CH_FILES, "File transfers", NotificationManager.IMPORTANCE_DEFAULT))
    }

    companion object {
        const val CH_CONNECTION = "connection"
        const val CH_SESSION = "session"
        const val CH_FILES = "files"
        lateinit var instance: HostLinkApp
            private set
    }
}
