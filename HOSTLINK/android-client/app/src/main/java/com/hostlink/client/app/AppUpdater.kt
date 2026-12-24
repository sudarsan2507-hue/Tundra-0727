package com.hostlink.client.app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import com.hostlink.client.BuildConfig
import com.hostlink.client.devicemanagement.ReceivedFileProvider
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * In-app updates from the project's GitHub "latest-apk" release.
 * CI publishes version.json next to the APK: {"version_code", "version_name", "apk_url", "sha256"}.
 * The new APK is downloaded, its SHA-256 checked, and handed to Android's installer:
 * the owner always confirms the install (Android does not allow silent updates for normal apps).
 */
object AppUpdater {
    const val VERSION_URL = "https://github.com/sudarsan2507-hue/Tundra-0727/releases/download/latest-apk/version.json"
    private const val TAG = "update"

    data class Info(val code: Int, val name: String, val apkUrl: String, val sha256: String)

    private val http = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS).followRedirects(true).followSslRedirects(true).build()

    /** Blocking. Returns the newer version, or null if this build is up to date (or the check failed). */
    fun checkNewer(): Info? = try {
        http.newCall(Request.Builder().url(VERSION_URL).header("Cache-Control", "no-cache").build()).execute().use { r ->
            if (!r.isSuccessful) return null
            val j = JSONObject(r.body!!.string())
            val info = Info(j.getInt("version_code"), j.optString("version_name"), j.getString("apk_url"), j.getString("sha256"))
            if (info.code > BuildConfig.VERSION_CODE) info else null
        }
    } catch (e: Exception) {
        Log.w(TAG, "update check failed", e); null
    }

    /** Blocking. Downloads the APK and verifies its SHA-256. progress: 0..100, or -1 if size unknown. */
    fun download(ctx: Context, info: Info, progress: (Int) -> Unit): File {
        val target = File(ReceivedFileProvider.receivedDir(ctx), "hostlink-update.apk")
        http.newCall(Request.Builder().url(info.apkUrl).build()).execute().use { r ->
            if (!r.isSuccessful) throw IllegalStateException("download failed: HTTP ${r.code}")
            val body = r.body!!
            val total = body.contentLength()
            val md = MessageDigest.getInstance("SHA-256")
            var done = 0L
            var lastPct = -2
            body.byteStream().use { input ->
                target.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n); md.update(buf, 0, n); done += n
                        val pct = if (total > 0) (done * 100 / total).toInt() else -1
                        if (pct != lastPct) { lastPct = pct; progress(pct) }
                    }
                }
            }
            val digest = md.digest().joinToString("") { "%02x".format(it) }
            if (!digest.equals(info.sha256, ignoreCase = true)) {
                if (!target.delete()) Log.w(TAG, "could not delete corrupted update $target")
                throw SecurityException("downloaded update is corrupted (SHA-256 mismatch)")
            }
        }
        return target
    }

    /** True if Android's installer was opened; false if the owner must first allow installs (settings opened). */
    fun install(ctx: Context, apk: File): Boolean {
        if (Build.VERSION.SDK_INT >= 26 && !ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return false
        }
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(ReceivedFileProvider.uriFor(ctx, apk), "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(intent)
        return true
    }
}
