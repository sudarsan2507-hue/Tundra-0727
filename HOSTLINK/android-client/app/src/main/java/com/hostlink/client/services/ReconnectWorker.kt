package com.hostlink.client.services

import android.app.ForegroundServiceStartNotAllowedException
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Log
import com.hostlink.client.app.Notifications
import com.hostlink.client.ui.MainActivity
import java.util.concurrent.TimeUnit

/**
 * Periodic watchdog (WorkManager, every 15 min when a network is available). If the owner
 * wants HOSTLINK connected but the service is not running (killed by the OS, OEM battery
 * manager, …) it restarts it. Android 12+ only allows that from the background when the
 * owner exempted HOSTLINK from battery optimisation; otherwise it posts a tap-to-reconnect
 * notification instead.
 */
class ReconnectWorker(ctx: Context, params: WorkerParameters) : Worker(ctx, params) {
    override fun doWork(): Result {
        val app = applicationContext as HostLinkApp
        if (!app.prefs.isPaired || !app.prefs.connectEnabled) return Result.success()
        if (HostLinkService.current != null) return Result.success()
        try {
            HostLinkService.start(applicationContext)
            Log.i("watchdog", "service restarted")
        } catch (e: Exception) {
            if (Build.VERSION.SDK_INT >= 31 && e is ForegroundServiceStartNotAllowedException) {
                val pi = PendingIntent.getActivity(applicationContext, 0, Intent(applicationContext, MainActivity::class.java),
                    PendingIntent.FLAG_IMMUTABLE)
                applicationContext.getSystemService(NotificationManager::class.java)!!.notify(Notifications.ID_RECONNECT,
                    Notifications.builder(applicationContext, HostLinkApp.CH_CONNECTION)
                        .setContentTitle("HOSTLINK is disconnected")
                        .setContentText("Tap to reconnect. Allow unrestricted battery use to reconnect automatically.")
                        .setContentIntent(pi).setAutoCancel(true).build())
            } else {
                Log.w("watchdog", "restart failed", e)
                return Result.retry()
            }
        }
        return Result.success()
    }

    companion object {
        fun schedule(context: Context) {
            val req = PeriodicWorkRequestBuilder<ReconnectWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("hostlink-watchdog", ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun cancel(context: Context) = WorkManager.getInstance(context).cancelUniqueWork("hostlink-watchdog")
    }
}
