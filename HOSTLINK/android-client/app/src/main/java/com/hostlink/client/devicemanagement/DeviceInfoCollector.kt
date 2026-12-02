package com.hostlink.client.devicemanagement

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import com.hostlink.client.BuildConfig
import com.hostlink.client.accessibility.HostLinkAccessibilityService
import com.hostlink.client.app.Prefs
import org.json.JSONObject
import java.util.Locale

/** Collects device information using only public APIs that need no extra permission. */
class DeviceInfoCollector(private val context: Context, private val prefs: Prefs) {

    fun battery(): JSONObject {
        val i: Intent? = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = i?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = i?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = i?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val plugged = i?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        val o = JSONObject()
        if (level >= 0 && scale > 0) o.put("battery_percent", (level * 100 / scale).coerceIn(0, 100))
        o.put("charging", status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL)
        o.put("plugged", when (plugged) { BatteryManager.BATTERY_PLUGGED_AC -> "ac"; BatteryManager.BATTERY_PLUGGED_USB -> "usb"; BatteryManager.BATTERY_PLUGGED_WIRELESS -> "wireless"; else -> "none" })
        i?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)?.takeIf { it != Int.MIN_VALUE }?.let { o.put("temperature_c", it / 10.0) }
        return o
    }

    fun network(): JSONObject {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val o = JSONObject()
        val caps = cm.activeNetwork?.let { cm.getNetworkCapabilities(it) }
        if (caps == null) return o.put("type", "none").put("validated", false)
        val type = when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_BLUETOOTH) -> "bluetooth"
            else -> "other"
        }
        return o.put("type", type)
            .put("vpn", caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN))
            .put("validated", caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED))
            .put("metered", !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED))
            .put("down_kbps", caps.linkDownstreamBandwidthKbps)
            .put("up_kbps", caps.linkUpstreamBandwidthKbps)
    }

    fun storage(): JSONObject {
        val data = StatFs(Environment.getDataDirectory().path)
        val o = JSONObject().put("total_bytes", data.totalBytes).put("free_bytes", data.availableBytes)
        context.getExternalFilesDir(null)?.let { ext ->
            runCatching { StatFs(ext.path) }.getOrNull()?.let { o.put("external_total_bytes", it.totalBytes).put("external_free_bytes", it.availableBytes) }
        }
        return o
    }

    fun memory(): JSONObject {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mi = ActivityManager.MemoryInfo().also { am.getMemoryInfo(it) }
        return JSONObject().put("total_bytes", mi.totalMem).put("available_bytes", mi.availMem).put("low_memory", mi.lowMemory)
    }

    fun capabilities(): JSONObject {
        val o = JSONObject()
        Prefs.CAPABILITIES.forEach { o.put(it, prefs.allowed(it)) }
        // Remote input additionally needs the accessibility service to be switched on.
        if (!HostLinkAccessibilityService.isEnabled(context)) o.put("remote_input", false)
        return o
    }

    /** DEVICE_STATUS payload. */
    fun status(): JSONObject {
        val b = battery()
        return JSONObject()
            .put("battery_percent", b.opt("battery_percent"))
            .put("charging", b.optBoolean("charging"))
            .put("android_version", Build.VERSION.RELEASE)
            .put("sdk_int", Build.VERSION.SDK_INT)
            .put("model", Build.MODEL)
            .put("manufacturer", Build.MANUFACTURER)
            .put("network", network())
            .put("storage", storage())
            .put("capabilities", capabilities())
            .put("app_version", BuildConfig.VERSION_NAME)
    }

    /** Full result for the device.info command. */
    fun full(): JSONObject = JSONObject()
        .put("device", JSONObject()
            .put("manufacturer", Build.MANUFACTURER).put("model", Build.MODEL).put("brand", Build.BRAND)
            .put("device", Build.DEVICE).put("android_version", Build.VERSION.RELEASE).put("sdk_int", Build.VERSION.SDK_INT)
            .put("security_patch", if (Build.VERSION.SDK_INT >= 23) Build.VERSION.SECURITY_PATCH else "")
            .put("locale", Locale.getDefault().toLanguageTag())
            .put("uptime_s", SystemClock.elapsedRealtime() / 1000))
        .put("battery", battery())
        .put("network", network())
        .put("storage", storage())
        .put("memory", memory())
        .put("capabilities", capabilities())
        .put("accessibility_enabled", HostLinkAccessibilityService.isEnabled(context))
        .put("app_version", BuildConfig.VERSION_NAME)
}
