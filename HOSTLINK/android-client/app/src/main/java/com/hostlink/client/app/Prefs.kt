package com.hostlink.client.app

import android.content.Context

/** Non-secret settings and the owner's capability grants. */
class Prefs(context: Context) {
    private val p = context.getSharedPreferences("hostlink", Context.MODE_PRIVATE)

    var serverUrl: String?
        get() = p.getString("server_url", null)
        set(v) = p.edit().putString("server_url", v).apply()
    var wsUrl: String?
        get() = p.getString("ws_url", null)
        set(v) = p.edit().putString("ws_url", v).apply()
    var deviceId: String?
        get() = p.getString("device_id", null)
        set(v) = p.edit().putString("device_id", v).apply()
    var deviceName: String
        get() = p.getString("device_name", android.os.Build.MODEL) ?: android.os.Build.MODEL
        set(v) = p.edit().putString("device_name", v).apply()
    /** Owner wants the connection kept alive (also after reboot). */
    var connectEnabled: Boolean
        get() = p.getBoolean("connect_enabled", true)
        set(v) = p.edit().putBoolean("connect_enabled", v).apply()

    // Everything is allowed by default: Android's own switches (accessibility, screen-share dialog)
    // and the per-session "Allow" are the real gates. The owner can still switch items off.
    fun allowed(capability: String): Boolean = p.getBoolean("cap.$capability", true)
    fun setAllowed(capability: String, value: Boolean) = p.edit().putBoolean("cap.$capability", value).apply()

    /** People the owner chose to "always allow": their requests skip the HOSTLINK question
     *  (Android's own screen-share dialog still appears every time). */
    var trustedHosts: Set<String>
        get() = p.getStringSet("trusted_hosts", emptySet())!!.toSet()
        set(v) = p.edit().putStringSet("trusted_hosts", v).apply()
    fun isTrusted(name: String) = name in trustedHosts

    val isPaired: Boolean get() = deviceId != null && wsUrl != null

    fun clearPairing() {
        p.edit().remove("server_url").remove("ws_url").remove("device_id").apply()
    }

    companion object {
        val CAPABILITIES = listOf("screen", "remote_input", "device_info", "apps", "files")
        val LABELS = mapOf(
            "screen" to "Screen sharing",
            "remote_input" to "Remote control (taps, swipes, typing)",
            "device_info" to "Device information & diagnostics",
            "apps" to "List & launch apps",
            "files" to "File transfer",
        )
    }
}
