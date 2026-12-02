package com.hostlink.client.devicemanagement

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import com.hostlink.client.accessibility.HostLinkAccessibilityService
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Notifications
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * apps.list / apps.info / apps.launch / apps.install.
 *
 * Android 10+ blocks activity starts from the background. HOSTLINK starts activities through
 * its accessibility service when the owner enabled it (an Android-documented exemption);
 * otherwise it posts a notification the owner can tap.
 */
class AppManager(private val context: Context) {
    private val pm = context.packageManager

    fun list(): JSONObject {
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        @Suppress("DEPRECATION")
        val activities = if (Build.VERSION.SDK_INT >= 33) pm.queryIntentActivities(launcher, PackageManager.ResolveInfoFlags.of(0))
        else pm.queryIntentActivities(launcher, 0)
        val seen = HashSet<String>()
        val apps = JSONArray()
        activities.sortedBy { it.loadLabel(pm).toString().lowercase() }.forEach { ri ->
            val pkg = ri.activityInfo.packageName
            if (!seen.add(pkg)) return@forEach
            val pi = packageInfo(pkg)
            apps.put(JSONObject()
                .put("package", pkg)
                .put("label", ri.loadLabel(pm).toString())
                .put("version", pi?.versionName)
                .put("system", (ri.activityInfo.applicationInfo.flags and ApplicationInfo.FLAG_SYSTEM) != 0))
        }
        return JSONObject().put("apps", apps).put("note", "Only apps with a launcher icon are visible (Android package visibility rules).")
    }

    @Suppress("DEPRECATION")
    private fun packageInfo(pkg: String, flags: Int = 0): PackageInfo? = try {
        if (Build.VERSION.SDK_INT >= 33) pm.getPackageInfo(pkg, PackageManager.PackageInfoFlags.of(flags.toLong())) else pm.getPackageInfo(pkg, flags)
    } catch (e: PackageManager.NameNotFoundException) { null }

    fun info(pkg: String): JSONObject {
        val pi = packageInfo(pkg, PackageManager.GET_PERMISSIONS) ?: throw IllegalArgumentException("package not found or not visible: $pkg")
        val ai = pi.applicationInfo
        val perms = JSONArray()
        pi.requestedPermissions?.forEachIndexed { i, p ->
            val granted = ((pi.requestedPermissionsFlags?.getOrNull(i) ?: 0) and PackageInfo.REQUESTED_PERMISSION_GRANTED) != 0
            perms.put(JSONObject().put("name", p).put("granted", granted))
        }
        val settings = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", pkg, null))
        val how = open(settings, "Open settings for ${ai?.loadLabel(pm) ?: pkg}")
        return JSONObject()
            .put("package", pkg)
            .put("label", ai?.loadLabel(pm)?.toString())
            .put("version", pi.versionName)
            .put("target_sdk", ai?.targetSdkVersion)
            .put("enabled", ai?.enabled)
            .put("first_install", pi.firstInstallTime)
            .put("last_update", pi.lastUpdateTime)
            .put("permissions", perms)
            .put("settings_opened", how)
    }

    fun launch(pkg: String): JSONObject {
        val intent = pm.getLaunchIntentForPackage(pkg) ?: throw IllegalArgumentException("$pkg has no launchable activity")
        val label = runCatching { pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString() }.getOrDefault(pkg)
        return JSONObject().put("package", pkg).put("launched", open(intent, "Open $label"))
    }

    /** Hands a downloaded APK to Android's package installer; the owner must confirm on the phone. */
    fun install(apk: File): JSONObject {
        if (Build.VERSION.SDK_INT >= 26 && !pm.canRequestPackageInstalls()) {
            val s = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
            open(s, "Allow HOSTLINK to install apps")
            throw IllegalStateException("Owner must allow 'Install unknown apps' for HOSTLINK Client (settings opened on the phone)")
        }
        val uri = ReceivedFileProvider.uriFor(context, apk)
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        return JSONObject().put("file", apk.name).put("installer", open(intent, "Install ${apk.name}"))
            .put("status", "pending_user_confirmation")
    }

    /** Returns "direct" if started via the accessibility service, else "notification". */
    private fun open(intent: Intent, title: String): String {
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        HostLinkAccessibilityService.instance?.let { if (it.launch(intent)) return "direct" }
        val nm = context.getSystemService(NotificationManager::class.java)!!
        val pi = PendingIntent.getActivity(context, title.hashCode(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(title.hashCode(), Notifications.builder(context, HostLinkApp.CH_SESSION)
            .setContentTitle("Host request: $title")
            .setContentText("Tap to continue. Enable the HOSTLINK accessibility service to allow this directly.")
            .setContentIntent(pi).setAutoCancel(true).build())
        return "notification"
    }
}
